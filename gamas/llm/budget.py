"""Provider-aware input/output token budgets for booklet requests.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Any

from ..config import Settings, note_routes
from ..llm_profiles import (
    ModelCapacity,
    model_capacity,
    task_output_tokens,
)
from ..llm_quota import (
    estimate_tokens,
)
from .dialects import (
    _build_request_for,
    request_payload_output_tokens,
)


def _capacity_parts(payload: dict) -> tuple[dict, dict]:
    """Separate schema from non-content request overhead in the actual dialect."""
    metadata = {key: value for key, value in payload.items()
                if key not in {"messages", "contents", "systemInstruction", "response_format", "generationConfig"}}
    response_format = payload.get("response_format", {})
    if isinstance(response_format, dict) and response_format.get("type") != "json_schema":
        metadata["response_format"] = response_format
        response_format = {}
    if generation := payload.get("generationConfig"):
        metadata["generationConfig"] = {key: value for key, value in generation.items() if key != "responseFormat"}
        response_format = generation.get("responseFormat", {})
    if "messages" in payload:
        metadata["messages"] = [{"role": item["role"], "content": ""} for item in payload["messages"]]
    elif "contents" in payload:
        metadata["contents"] = [{"role": "user", "parts": [{"text": ""}]}]
        if "systemInstruction" in payload:
            metadata["systemInstruction"] = {"parts": [{"text": ""}]}
    return metadata, response_format


@dataclass(frozen=True, slots=True)
class ChunkBudget:
    """One auditable, provider-aware request budget for booklet content.

    Token accounting follows the actual provider dialect: model context,
    system prompt, request framing/metadata, schema, reserved output, and the
    configured safety margin are recorded independently. Character ceilings
    are derived from the remaining input tokens and then lowered only by the
    explicit operator chunk/packing ceilings.
    """

    task: str
    provider: str
    capability_source: str
    context_tokens: int
    system_tokens: int
    request_metadata_tokens: int
    schema_tokens: int
    reserved_output_tokens: int
    safety_margin_tokens: int
    input_tokens: int
    chars_per_token: float
    configured_char_ceiling: int
    configured_pack_target: int
    provider_budgets: tuple[tuple[str, int], ...] = ()

    @property
    def provider_char_ceiling(self) -> int:
        return max(0, int(self.input_tokens * self.chars_per_token))

    @property
    def chunk_char_ceiling(self) -> int:
        if self.configured_char_ceiling > 0:
            return min(self.configured_char_ceiling, self.provider_char_ceiling)
        return self.provider_char_ceiling

    @property
    def pack_target_chars(self) -> int:
        if self.configured_pack_target <= 0:
            return 0
        return min(self.configured_pack_target, self.chunk_char_ceiling)

    def fits_user_message(self, user: str) -> bool:
        """Check a fully rendered user message against the residual input budget.

        Callers building complete messages should create the budget with empty
        ``user_metadata``; the complete message is then counted exactly once.
        """
        return self.input_tokens > 0 and estimate_tokens(
            user, chars_per_token=self.chars_per_token,
        ) <= self.input_tokens

    def diagnostics(self) -> dict[str, Any]:
        """Content-free fields suitable for structured operational logging."""
        return {
            "task": self.task,
            "provider": self.provider or "configured-local",
            "capability_source": self.capability_source,
            "context_tokens": self.context_tokens,
            "system_tokens": self.system_tokens,
            "request_metadata_tokens": self.request_metadata_tokens,
            "schema_tokens": self.schema_tokens,
            "reserved_output_tokens": self.reserved_output_tokens,
            "safety_margin_tokens": self.safety_margin_tokens,
            "input_tokens": self.input_tokens,
            "chunk_char_ceiling": self.chunk_char_ceiling,
            "pack_target_chars": self.pack_target_chars,
            "provider_budgets": dict(self.provider_budgets),
        }


def _chunk_budget_for_payload(
    settings: Settings, capacity: ModelCapacity, system: str, user_metadata: str,
    payload: dict, *, output_tokens: int, task: str, provider_budgets: tuple[tuple[str, int], ...] = (),
) -> ChunkBudget:
    metadata, schema = _capacity_parts(payload)
    capacity = replace(capacity, context_window=min(capacity.context_window, settings.note_context_tokens))
    ratio = settings.llm_token_estimation_chars_per_token
    system_tokens = estimate_tokens(system, chars_per_token=ratio) if system else 0
    request_tokens = estimate_tokens(
        user_metadata + json.dumps(metadata, ensure_ascii=False), chars_per_token=ratio,
    )
    schema_tokens = estimate_tokens(json.dumps(schema, ensure_ascii=False), chars_per_token=ratio) if schema else 0
    input_tokens = capacity.available_input_tokens(
        system_prompt_tokens=system_tokens,
        request_metadata_tokens=request_tokens,
        schema_tokens=schema_tokens,
        reserved_output_tokens=output_tokens,
    )
    char_ceiling = settings.note_chunk_chars if task == "BOOKLET_GENERATION" else 0
    pack_target = settings.note_pack_target_chars if task == "BOOKLET_GENERATION" else 0
    return ChunkBudget(
        task=task, provider=capacity.provider, capability_source=capacity.capability_source,
        context_tokens=capacity.context_window, system_tokens=system_tokens,
        request_metadata_tokens=request_tokens, schema_tokens=schema_tokens,
        reserved_output_tokens=output_tokens, safety_margin_tokens=capacity.safety_margin,
        input_tokens=input_tokens, chars_per_token=ratio,
        configured_char_ceiling=char_ceiling, configured_pack_target=pack_target,
        provider_budgets=provider_budgets,
    )


def build_chunk_budget(
    settings: Settings, *, system: str, user_metadata: str, schema: dict | None, task: str,
    char_ceiling: int | None = None, pack_target: int | None = None,
) -> ChunkBudget:
    """Build the authoritative input/output budget across configured routes.

    The tightest configured failover route wins, including a non-positive
    capacity; an unusable fallback is never ignored in favor of a larger
    primary window because the router could still send to that fallback.
    """
    output = task_output_tokens(settings, task)
    candidates: list[ChunkBudget] = []
    for route in note_routes(settings):
        capacity = model_capacity(route, settings)
        _, _, wire = _build_request_for(
            route, replace(settings, note_max_output_tokens=output), system, "", schema=schema,
        )
        candidates.append(_chunk_budget_for_payload(
            settings, capacity, system, user_metadata, wire,
            output_tokens=request_payload_output_tokens(wire) or output, task=task,
        ))
    if candidates:
        tightest = min(candidates, key=lambda candidate: candidate.input_tokens)
        budgets = tuple((candidate.provider, candidate.input_tokens) for candidate in candidates)
        budget = replace(tightest, provider_budgets=budgets)
    else:
        # No transport is attempted without credentials. Use explicit operating
        # limits, not an invented provider profile, for deterministic source-only
        # fitting and offline tests.
        local = ModelCapacity(
            "", "", settings.note_context_tokens, output,
            settings.note_capacity_safety_tokens, "config:booklet operating limits",
        )
        budget = _chunk_budget_for_payload(
            settings, local, system, user_metadata,
            {"response_format": {"type": "json_schema", "schema": schema}} if schema else {},
            output_tokens=output, task=task,
        )
    if char_ceiling is not None or pack_target is not None:
        budget = replace(
            budget,
            configured_char_ceiling=(budget.configured_char_ceiling if char_ceiling is None else max(0, char_ceiling)),
            configured_pack_target=(budget.configured_pack_target if pack_target is None else max(0, pack_target)),
        )
    return budget


def _estimated_budget(
    settings: Settings, capacity: ModelCapacity, system: str, user_metadata: str,
    payload: dict, *, output_tokens: int,
) -> int:
    """Compatibility adapter to the shared ``ChunkBudget`` calculation."""
    return _chunk_budget_for_payload(
        settings, capacity, system, user_metadata, payload,
        output_tokens=output_tokens, task="LLM_REQUEST",
    ).input_tokens


def booklet_input_budget(
    settings: Settings, *, system: str, user_metadata: str, schema: dict | None, task: str,
) -> int:
    """Compatibility adapter returning the shared budget's remaining input tokens."""
    return build_chunk_budget(
        settings, system=system, user_metadata=user_metadata, schema=schema, task=task,
    ).input_tokens
