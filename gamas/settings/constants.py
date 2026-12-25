"""Shipped constants: defaults, model ids, provider policy and plan fields.

Everything here is a literal or a value derived from ``gamas.billing`` — no
environment is read. ``gamas.config`` re-exports every name, so imports from
the old path keep working.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from ..billing import FREE_PLAN_CREDITS, PAID_PLAN_SPECS
from .primitives import TRUTHY

logger = logging.getLogger("gamas.config")

# Re-exported so ``gamas.config`` keeps exposing the names the historic module
# imported for its own type/field work (``Path``, ``dataclass``, the plan
# catalogue values). Nothing here reads the environment.
USED_NAMES = (Path, dataclass, FREE_PLAN_CREDITS, PAID_PLAN_SPECS, TRUTHY)


#: CR-3: the booklet is always produced in FULL (class-replacement) mode.
#: The tuple is kept (with a single value) because the note model still
#: normalises the stored ``note_mode`` field through it for backward
#: compatibility with previously archived booklets.
RAW_TEXT_PROFILES = ("plain", "timestamped")

#: The approved LLM providers, with the request style each one speaks.
#: ``openrouter``/``avalai``/``openai_compatible`` are OpenAI-compatible
#: chat-completions APIs; ``gemini`` has its own contract. This frozenset is the
#: single authoritative provider allowlist: nothing outside it can ever route a
#: request, regardless of which environment variables or settings an operator
#: sets. ``openai_compatible`` is the operator-configured generic gateway
#: (OpenAI, OpenRouter, a local vLLM/Ollama, …): it has no default base URL or
#: model, so it can only route once ``OPENAI_COMPAT_BASE_URL`` and
#: ``OPENAI_COMPAT_MODEL`` are set explicitly.
APPROVED_LLM_PROVIDERS = frozenset({"gemini", "avalai", "openrouter", "openai_compatible"})
NOTE_PROVIDER_SLUGS = ("gemini", "avalai", "openrouter", "openai_compatible")

NOTE_REQUEST_STYLE = {
    "openrouter": "openai",
    "gemini": "gemini",
    "avalai": "openai",
    "openai_compatible": "openai",
}
NOTE_PROVIDER_LABELS = {
    "openrouter": "OpenRouter",
    "gemini": "Gemini",
    "avalai": "AvalAI",
    "openai_compatible": "OpenAI-compatible",
}
#: OpenAI ``response_format`` JSON mode is only sent to providers whose public
#: API documents it, so asking for it elsewhere would be an unsupported
#: parameter. The generic gateway's structured-output mode is chosen by
#: ``OPENAI_COMPAT_STRUCTURED_OUTPUT`` (``json_object`` by default, ``none``
#: for a server that rejects ``response_format``).
NOTE_JSON_OBJECT_PROVIDERS = frozenset({"openrouter", "avalai", "openai_compatible"})
#: Documented API defaults per provider. Each default pins one active model
#: whose endpoint limits and wire contract are explicitly registered in
#: :mod:`gamas.llm_profiles` (overridable via environment variables).
DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODEL = "nvidia/nemotron-3.5-super-vl:free"
#: Google AI Studio's active Gemini 3.5 Flash-Lite model: 1M context, 65,536
#: max output tokens, native ``responseFormat.text`` JSON output, and
#: ``thinkingLevel`` control (``minimal`` default).
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
#: AvalAI OpenAI-compatible gateway (``https://api.avalai.ir/v1``) serving
#: ``deepseek-v4.1-flash`` (base ``DeepSeek-V4.1-Flash-1017``): 1M input,
#: 393,216 (384K) max output tokens, documented JSON / ``json_schema`` output,
#: and prompt caching (https://docs.avalai.ir/en/providers/deepseek).
DEFAULT_AVALAI_BASE_URL = "https://api.avalai.ir/v1"
DEFAULT_AVALAI_MODEL = "deepseek-v4.1-flash"
#: Gemini 3.5 Flash-Lite ``generationConfig.thinkingConfig.thinkingLevel``
#: enum (``minimal`` is Google's default for high-throughput extraction).
DEFAULT_GEMINI_THINKING_LEVEL = "minimal"
GEMINI_THINKING_LEVELS = ("minimal", "low", "medium", "high")
NOTE_BASE_URL_DEFAULTS = {
    "openrouter": DEFAULT_OPENROUTER_BASE_URL,
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "avalai": DEFAULT_AVALAI_BASE_URL,
    # Deliberately empty: a generic gateway never defaults to a third party.
    "openai_compatible": "",
}

#: Default note failover order: AvalAI first, then Gemini, then OpenRouter as
#: the emergency last fallback. Only approved providers can appear in the
#: chain and a slug without its own credential is skipped. Task-specific
#: policy takes priority over the configured order; OpenRouter stays last.
#:
#: This is a *project-wide* default, not a deployment recommendation: a
#: deployment can narrow it (e.g. ``NOTE_PROVIDERS=gemini,openrouter``, see
#: ``docs/PROVIDERS.md``) without changing what other deployments get out of
#: the box.
DEFAULT_NOTE_PROVIDERS = "avalai,gemini,openrouter"

DEFAULT_NOTE_MODELS = {
    "gemini": DEFAULT_GEMINI_MODEL,
    "openrouter": DEFAULT_OPENROUTER_MODEL,
    "avalai": DEFAULT_AVALAI_MODEL,
    # No default model: the operator names the model their gateway serves.
    "openai_compatible": "",
}

#: ``OPENAI_COMPAT_STRUCTURED_OUTPUT`` values: the OpenAI ``response_format``
#: the generic gateway receives when a JSON schema is available.
OPENAI_COMPAT_STRUCTURED_OUTPUT_MODES = ("json_object", "json_schema", "none")
DEFAULT_OPENAI_COMPAT_STRUCTURED_OUTPUT = "json_object"
#: Bounds of ``OPENAI_COMPAT_HEADERS`` (a JSON object of extra request headers).
#: Overflow is refused (the whole setting is ignored with a warning naming only
#: the variable), never truncated.
MAX_OPENAI_COMPAT_HEADERS = 16
MAX_OPENAI_COMPAT_HEADER_VALUE_CHARS = 2048
MAX_OPENAI_COMPAT_HEADERS_RAW_CHARS = 16384
#: Headers the application owns; an operator header may not replace them.
RESERVED_OPENAI_COMPAT_HEADERS = frozenset(
    {"authorization", "content-type", "content-length", "host", "accept",
     "accept-encoding", "connection", "transfer-encoding"}
)

#: Context window assumed for one note request when the operator does not say.
#: It is the *smallest* window among the configured models that matters, because
#: the chain must fit the tightest provider that may answer. The operational
#: budget stays below the 1M reference model windows while giving ample room
#: for packed multi-topic requests and the conservative Persian character-to-
#: token estimate in ``notes.py``.
DEFAULT_NOTE_CONTEXT_TOKENS = 262144
#: Per-chunk character ceiling of one note request (an upper bound that the
#: token budget in ``notes.effective_chunk_chars`` may still shrink).
DEFAULT_NOTE_CHUNK_CHARS = 64000
#: Target character budget for packing consecutive small topics/pages/slides
#: into a single booklet-generation request so typical sources (~<=50k chars)
#: complete in 1–3 parallel requests instead of fragmenting per page/slide.
#: Set ``NOTE_PACK_TARGET_CHARS=0`` to disable cross-topic packing.
DEFAULT_NOTE_PACK_TARGET_CHARS = 20000
#: Output-token budget sent as ``max_tokens`` / ``maxOutputTokens`` on every
#: note request. Matches Gemini 3.5 Flash-Lite's native 65,536 completion cap
#: and stays within OpenRouter (131,072) and AvalAI (393,216) caps so packed
#: multi-topic responses do not hit ``finish_reason=length``.
DEFAULT_NOTE_MAX_OUTPUT_TOKENS = 65536
#: Maximum repair requests per booklet. The effective budget is further
#: bounded by booklet size (one request per two sections/topics, rounded up).
#: The hard environment parser ceiling is eight; zero disables provider repairs.
DEFAULT_NOTE_REPAIR_BUDGET = 4
MAX_NOTE_REPAIR_BUDGET = 8
#: Wall-clock deadline of one note request, in seconds. A hung provider must
#: not inherit the media pipeline's multi-hour read timeout — but the deadline must
#: still be long enough for a packed request's output to be produced by a slow
#: (free-tier, shared-pool) gateway.
DEFAULT_NOTE_REQUEST_TIMEOUT_SECONDS = 1200.0
#: Conservative output speed (tokens per second) a free or shared note
#: gateway is assumed to sustain. Used only to warn that a configured output
#: budget cannot be produced inside the request deadline — the warning is
#: advisory, because a fast or paid gateway easily beats this estimate.
MIN_NOTE_OUTPUT_TOKENS_PER_SECOND = 20.0
#: Reasoning-effort levels accepted for OpenRouter's unified ``reasoning``
#: object (``none`` disables thinking via ``{"enabled": False}``; all other
#: levels send ``{"effort": level, "exclude": True}``). ``ultra`` is accepted
#: as an alias of ``max``.
NOTE_REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
#: A request needs at least this much room for the transcript itself.
MIN_NOTE_INPUT_TOKENS = 4096
#: Headroom for the note system prompt and provider/request scaffolding.
MIN_NOTE_PROMPT_TOKENS = 4096

#: Environment variable -> resolved Settings attribute -> canonical default.
#: Pack sizes are derived from the one catalog in ``billing.PAID_PLAN_SPECS``;
#: configuration parsing cannot drift to a second set of amounts. Prices
#: default to ``0`` (not configured → the pack is not sold). Packs have no
#: validity setting: purchased credits never expire, so the former
#: ``PLAN_*_VALIDITY_DAYS`` variables are no longer read (see
#: :data:`RETIRED_PLAN_ENV`).
PLAN_ENV_FIELDS: tuple[tuple[str, str, int], ...] = (
    (("FREE_PLAN_CREDITS", "free_plan_credits", FREE_PLAN_CREDITS),)
    + tuple(
        field
        for spec in PAID_PLAN_SPECS
        for field in (
            (f"{spec.env}_CREDITS", f"{spec.key}_credits", spec.credits),
            (
                f"{spec.env}_ORIGINAL_PRICE_TOMAN",
                f"{spec.key}_original_price_toman",
                spec.original_price_toman,
            ),
            (
                f"{spec.env}_PRICE_TOMAN",
                f"{spec.key}_price_toman",
                spec.price_toman,
            ),
        )
    )
)

#: Former pack-validity variables. They are ignored (packs never expire);
#: ``gamas.config`` reports one that is still set as an advisory.
RETIRED_PLAN_ENV: tuple[str, ...] = tuple(
    f"{spec.env}_VALIDITY_DAYS" for spec in PAID_PLAN_SPECS
)

#: Upload ceilings default to 1 GiB. Operators must provision adequate disk and
#: processing capacity before enabling these limits on constrained hosts.
DEFAULT_MAX_FILE_SIZE_BYTES = 1024**3
DEFAULT_TEMP_MIN_FREE_BYTES = 64 * 1024**2
DEFAULT_MAX_MEDIA_DURATION_SECONDS = 2 * 60 * 60
DEFAULT_PRESENTATION_MAX_CLIPS = 50
DEFAULT_PRESENTATION_MAX_DURATION_SECONDS = 2 * 60 * 60
DEFAULT_PRESENTATION_MAX_UNPACKED_BYTES = 1024**3
DEFAULT_PRESENTATION_MAX_TEMP_BYTES = 2 * 1024**3

#: Default stage and provider concurrency controls tuned conservatively for
#: shared cPanel hosting (1 GB RAM, limited CPU, disk I/O and process slots).
DEFAULT_MAX_CONCURRENT_DOWNLOADS = 2
DEFAULT_MAX_CONCURRENT_UPLOADS = 2
DEFAULT_LLM_PRIMARY_MAX_IN_FLIGHT = 3
DEFAULT_LLM_FALLBACK_MAX_IN_FLIGHT = 1
#: How long a request may wait for any note-provider slot when every configured
#: route is at its in-flight cap. It must be comparable to how long an attempt
#: legitimately holds a slot (up to ``NOTE_REQUEST_TIMEOUT_SECONDS``): a 30 s
#: bound made excess chunk requests fail whenever a single configured route's
#: slots were busy with slow completions. 300 s is the bounded wait; primary
#: saturation still overflows to a secondary route in 0 ms whenever one has a
#: free slot.
DEFAULT_LLM_SLOT_WAIT_TIMEOUT_SECONDS = 300.0
DEFAULT_DEDUP_WINDOW_SECONDS = 120.0
#: Bounded concurrency for user-facing Free Office build, note and delivery
#: operations; kept separate from lecture and learning-generation queues.
DEFAULT_OFFICE_JOB_CONCURRENCY = 2

#: Shipped note-layer performance defaults. Each is a documented trade-off, so
#: they live here rather than as literals in ``from_env``:
#:
#: * ``NOTE_CONCURRENCY`` — the map phase never starts more requests than there
#:   are chunks (capped at 8); 3 keeps per-job request bursts modest on shared hosts.
#: * ``NOTE_TTFB_TIMEOUT_SECONDS`` — a route that has not produced a first byte
#:   within 60 s is treated as an ambiguous outcome: dispatch stops rather than
#:   starting a duplicate completion on another route.
DEFAULT_NOTE_CONCURRENCY = 3
DEFAULT_NOTE_TTFB_TIMEOUT_SECONDS = 60.0



#: Deprecation diagnostics only: none of these names is read into Settings.
#: ``from_env`` warns with the *names* (never the values) when any is present so
#: a preserved deployment environment cannot brick startup or expose secrets.
LEGACY_LLM_ENV_VARS = (
    "NARA_API_KEY", "NARA_BASE_URL", "NARA_MODEL",
    "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL",
    "GROQ_API_KEY", "GROQ_BASE_URL", "GROQ_MODEL",
    "CEREBRAS_API_KEY", "CEREBRAS_BASE_URL", "CEREBRAS_MODEL",
    "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL",
    "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL",
    "NOTE_PROVIDER", "NOTE_API_KEY", "NOTE_BASE_URL", "NOTE_MODEL",
    "NOTE_GEMINI_THINKING_BUDGET", "NOTE_HEDGE_AFTER_SECONDS",
)


#: Container policies for the prepared audio. ``auto`` weighs encoder CPU
#: against transfer time; the others force one container.
AUDIO_FORMAT_POLICIES = ("auto", "wav", "opus")


NOTE_PDF_ENGINES = ("typst", "reportlab")


#: The two evidence-gate behaviours. ``repair`` is the default; ``warn`` exists
#: so an operator can observe the audit on real lectures before it is allowed
#: to change an answer.
NOTE_QUALITY_GATES = ("repair", "warn")
