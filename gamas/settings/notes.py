"""Note-generation providers (routing, credentials, models) and the booklet knobs.

Parsed once from the environment by :meth:`NoteSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass

from .constants import (
    DEFAULT_AVALAI_BASE_URL,
    DEFAULT_AVALAI_MODEL,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_GEMINI_THINKING_LEVEL,
    DEFAULT_NOTE_CHUNK_CHARS,
    DEFAULT_NOTE_CONCURRENCY,
    DEFAULT_NOTE_CONTEXT_TOKENS,
    DEFAULT_NOTE_MAX_OUTPUT_TOKENS,
    DEFAULT_NOTE_PACK_TARGET_CHARS,
    DEFAULT_NOTE_PROVIDERS,
    DEFAULT_NOTE_REPAIR_BUDGET,
    DEFAULT_NOTE_REQUEST_TIMEOUT_SECONDS,
    DEFAULT_NOTE_TTFB_TIMEOUT_SECONDS,
    DEFAULT_OPENAI_COMPAT_STRUCTURED_OUTPUT,
    DEFAULT_OPENROUTER_BASE_URL,
    DEFAULT_OPENROUTER_MODEL,
    MAX_NOTE_REPAIR_BUDGET,
    OPENAI_COMPAT_STRUCTURED_OUTPUT_MODES,
)
from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin
from .providers import (
    _normalize_api_key,
    _parse_note_providers,
    normalize_note_base_url,
    parse_llm_fallback,
    parse_llm_provider,
    parse_openai_compat_headers,
)
from .resolvers import (
    normalize_note_compile_provider,
    resolve_gemini_thinking_level,
    resolve_note_mode,
    resolve_note_pdf_engine,
    resolve_note_quality_gate,
    resolve_note_reasoning_effort,
)


@dataclass(frozen=True, slots=True)
class NoteSettings(DomainFieldsMixin):
    """Note-generation providers (routing, credentials, models) and the booklet knobs."""

    note_providers: tuple[str, ...]
    openrouter_api_key: str
    openrouter_base_url: str
    openrouter_model: str
    gemini_api_key: str
    gemini_model: str
    avalai_api_key: str
    avalai_base_url: str
    avalai_model: str
    gemini_thinking_level: str
    note_context_tokens: int
    note_mode: str
    note_max_output_tokens: int
    note_request_timeout: float
    note_json_mode: bool
    note_chunk_chars: int
    note_concurrency: int
    note_compile: bool
    note_global_outline: bool
    note_compile_max_chars: int
    note_reasoning_effort: str
    note_strict_grounding: bool
    note_quality_gate: str
    note_openrouter_throughput: bool
    note_structured_output: bool
    note_progressive_booklet: bool
    note_compile_provider: str
    note_ttfb_timeout: float = DEFAULT_NOTE_TTFB_TIMEOUT_SECONDS
    note_pack_target_chars: int = DEFAULT_NOTE_PACK_TARGET_CHARS
    note_unknown_model_context_tokens: int = 32_768
    note_unknown_model_max_output_tokens: int = 4_096
    note_capacity_safety_tokens: int = 512
    note_compile_max_output_tokens: int = 4096
    note_repair_max_output_tokens: int = 4096
    note_completeness_fill: bool = True
    note_repair_budget: int = DEFAULT_NOTE_REPAIR_BUDGET
    note_enable_deterministic_fallback: bool = True
    note_pdf_engine: str = "typst"
    #: ``LLM_PROVIDER``: explicit primary provider (``""`` keeps the
    #: ``NOTE_PROVIDERS`` task policy). ``LLM_FALLBACK``: ordered fallbacks.
    llm_provider: str = ""
    llm_fallback: tuple[str, ...] = ()
    #: Generic OpenAI-compatible gateway (``openai_compatible``).
    openai_compat_api_key: str = ""
    openai_compat_base_url: str = ""
    openai_compat_model: str = ""
    openai_compat_headers: tuple[tuple[str, str], ...] = ()
    #: Per-request deadline for the generic gateway; ``0`` uses
    #: ``NOTE_REQUEST_TIMEOUT_SECONDS``.
    openai_compat_timeout: float = 0.0
    openai_compat_structured_output: str = DEFAULT_OPENAI_COMPAT_STRUCTURED_OUTPUT
    #: Declared model limits for the generic gateway; ``0`` uses the
    #: ``NOTE_UNKNOWN_MODEL_*`` policy.
    openai_compat_context_tokens: int = 0
    openai_compat_max_output_tokens: int = 0

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> NoteSettings:
        """Parse the notes settings from the environment."""
        raw_note_providers = primitives.env("NOTE_PROVIDERS", DEFAULT_NOTE_PROVIDERS)
        note_providers = _parse_note_providers(raw_note_providers)
        openrouter_api_key = _normalize_api_key(primitives.env("OPENROUTER_API_KEY"))
        openrouter_base_url = (
            normalize_note_base_url(
                primitives.env("OPENROUTER_BASE_URL", DEFAULT_OPENROUTER_BASE_URL), "openrouter"
            )
        )
        openrouter_model = primitives.env("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL)
        gemini_api_key = _normalize_api_key(primitives.env("GEMINI_API_KEY"))
        gemini_model = primitives.env("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        avalai_api_key = _normalize_api_key(primitives.env("AVALAI_API_KEY"))
        avalai_base_url = (
            normalize_note_base_url(
                primitives.env("AVALAI_BASE_URL", DEFAULT_AVALAI_BASE_URL), "avalai"
            )
        )
        avalai_model = primitives.env("AVALAI_MODEL", DEFAULT_AVALAI_MODEL)
        gemini_thinking_level = (
            resolve_gemini_thinking_level(
                primitives.env("NOTE_GEMINI_THINKING_LEVEL", DEFAULT_GEMINI_THINKING_LEVEL)
            )
        )
        note_context_tokens = (
            primitives.env_int(
                "NOTE_CONTEXT_TOKENS", DEFAULT_NOTE_CONTEXT_TOKENS, minimum=2048
            )
        )
        note_mode = resolve_note_mode(primitives.env("NOTE_MODE"))
        note_max_output_tokens = (
            primitives.env_int(
                "NOTE_MAX_OUTPUT_TOKENS", DEFAULT_NOTE_MAX_OUTPUT_TOKENS, minimum=256
            )
        )
        note_request_timeout = (
            primitives.env_float(
                "NOTE_REQUEST_TIMEOUT_SECONDS",
                DEFAULT_NOTE_REQUEST_TIMEOUT_SECONDS,
                minimum=30.0,
                maximum=3600.0,
            )
        )
        note_json_mode = primitives.env_bool("NOTE_JSON_MODE", False)
        note_chunk_chars = (
            primitives.env_int(
                "NOTE_CHUNK_CHARS", DEFAULT_NOTE_CHUNK_CHARS, minimum=0, maximum=200_000
            )
        )
        note_concurrency = (
            primitives.env_int(
                "NOTE_CONCURRENCY", DEFAULT_NOTE_CONCURRENCY, minimum=1, maximum=8
            )
        )
        note_compile = primitives.env_bool("NOTE_COMPILE", False)
        note_global_outline = primitives.env_bool("NOTE_GLOBAL_OUTLINE", True)
        note_compile_max_chars = (
            primitives.env_int(
                "NOTE_COMPILE_MAX_CHARS", 0, minimum=0, maximum=2_000_000
            )
        )
        note_reasoning_effort = resolve_note_reasoning_effort(primitives.env("NOTE_REASONING_EFFORT"))
        note_strict_grounding = primitives.env_bool("NOTE_STRICT_GROUNDING", False)
        note_quality_gate = resolve_note_quality_gate(primitives.env("NOTE_QUALITY_GATE"))
        note_openrouter_throughput = primitives.env_bool("NOTE_OPENROUTER_THROUGHPUT", True)
        note_structured_output = primitives.env_bool("NOTE_STRUCTURED_OUTPUT", True)
        note_progressive_booklet = primitives.env_bool("NOTE_PROGRESSIVE_BOOKLET", False)
        note_compile_provider = (
            normalize_note_compile_provider(
                primitives.env("NOTE_COMPILE_PROVIDER")
            )
        )
        note_ttfb_timeout = (
            primitives.env_float(
                "NOTE_TTFB_TIMEOUT_SECONDS",
                DEFAULT_NOTE_TTFB_TIMEOUT_SECONDS,
                minimum=0.0,
                maximum=3600.0,
            )
        )
        note_pack_target_chars = (
            primitives.env_int(
                "NOTE_PACK_TARGET_CHARS",
                DEFAULT_NOTE_PACK_TARGET_CHARS,
                minimum=0,
                maximum=200_000,
            )
        )
        note_unknown_model_context_tokens = primitives.env_int("NOTE_UNKNOWN_MODEL_CONTEXT_TOKENS", 32_768, minimum=2048)
        note_unknown_model_max_output_tokens = primitives.env_int("NOTE_UNKNOWN_MODEL_MAX_OUTPUT_TOKENS", 4_096, minimum=256)
        note_capacity_safety_tokens = primitives.env_int("NOTE_CAPACITY_SAFETY_TOKENS", 512, minimum=0)
        note_compile_max_output_tokens = primitives.env_int("NOTE_COMPILE_MAX_OUTPUT_TOKENS", 4096, minimum=0)
        note_repair_max_output_tokens = primitives.env_int("NOTE_REPAIR_MAX_OUTPUT_TOKENS", 4096, minimum=0)
        note_completeness_fill = primitives.env_bool("NOTE_COMPLETENESS_FILL", True)
        note_repair_budget = (
            primitives.env_int(
                "NOTE_REPAIR_BUDGET", DEFAULT_NOTE_REPAIR_BUDGET,
                minimum=0, maximum=MAX_NOTE_REPAIR_BUDGET,
            )
        )
        note_enable_deterministic_fallback = (
            primitives.env_bool(
                "NOTE_ENABLE_DETERMINISTIC_FALLBACK", True
            )
        )
        note_pdf_engine = resolve_note_pdf_engine(primitives.env("NOTE_PDF_ENGINE"))
        llm_provider = parse_llm_provider(primitives.env("LLM_PROVIDER"))
        llm_fallback = (
            parse_llm_fallback(primitives.env("LLM_FALLBACK"), llm_provider)
            if llm_provider else ()
        )
        openai_compat_api_key = _normalize_api_key(primitives.env("OPENAI_COMPAT_API_KEY"))
        openai_compat_base_url = normalize_note_base_url(
            primitives.env("OPENAI_COMPAT_BASE_URL"), "openai_compatible"
        )
        openai_compat_model = primitives.env("OPENAI_COMPAT_MODEL").strip()
        openai_compat_headers = parse_openai_compat_headers(primitives.env("OPENAI_COMPAT_HEADERS"))
        openai_compat_timeout = primitives.env_float(
            "OPENAI_COMPAT_TIMEOUT_SECONDS", 0.0, minimum=0.0, maximum=3600.0
        )
        structured = primitives.env("OPENAI_COMPAT_STRUCTURED_OUTPUT").strip().lower()
        openai_compat_structured_output = (
            structured if structured in OPENAI_COMPAT_STRUCTURED_OUTPUT_MODES
            else DEFAULT_OPENAI_COMPAT_STRUCTURED_OUTPUT
        )
        openai_compat_context_tokens = primitives.env_int(
            "OPENAI_COMPAT_CONTEXT_TOKENS", 0, minimum=0, maximum=10_000_000
        )
        openai_compat_max_output_tokens = primitives.env_int(
            "OPENAI_COMPAT_MAX_OUTPUT_TOKENS", 0, minimum=0, maximum=1_000_000
        )
        return cls(
            note_providers=note_providers,
            openrouter_api_key=openrouter_api_key,
            openrouter_base_url=openrouter_base_url,
            openrouter_model=openrouter_model,
            gemini_api_key=gemini_api_key,
            gemini_model=gemini_model,
            avalai_api_key=avalai_api_key,
            avalai_base_url=avalai_base_url,
            avalai_model=avalai_model,
            gemini_thinking_level=gemini_thinking_level,
            note_context_tokens=note_context_tokens,
            note_mode=note_mode,
            note_max_output_tokens=note_max_output_tokens,
            note_request_timeout=note_request_timeout,
            note_json_mode=note_json_mode,
            note_chunk_chars=note_chunk_chars,
            note_concurrency=note_concurrency,
            note_compile=note_compile,
            note_global_outline=note_global_outline,
            note_compile_max_chars=note_compile_max_chars,
            note_reasoning_effort=note_reasoning_effort,
            note_strict_grounding=note_strict_grounding,
            note_quality_gate=note_quality_gate,
            note_openrouter_throughput=note_openrouter_throughput,
            note_structured_output=note_structured_output,
            note_progressive_booklet=note_progressive_booklet,
            note_compile_provider=note_compile_provider,
            note_ttfb_timeout=note_ttfb_timeout,
            note_pack_target_chars=note_pack_target_chars,
            note_unknown_model_context_tokens=note_unknown_model_context_tokens,
            note_unknown_model_max_output_tokens=note_unknown_model_max_output_tokens,
            note_capacity_safety_tokens=note_capacity_safety_tokens,
            note_compile_max_output_tokens=note_compile_max_output_tokens,
            note_repair_max_output_tokens=note_repair_max_output_tokens,
            note_completeness_fill=note_completeness_fill,
            note_repair_budget=note_repair_budget,
            note_enable_deterministic_fallback=note_enable_deterministic_fallback,
            note_pdf_engine=note_pdf_engine,
            llm_provider=llm_provider,
            llm_fallback=llm_fallback,
            openai_compat_api_key=openai_compat_api_key,
            openai_compat_base_url=openai_compat_base_url,
            openai_compat_model=openai_compat_model,
            openai_compat_headers=openai_compat_headers,
            openai_compat_timeout=openai_compat_timeout,
            openai_compat_structured_output=openai_compat_structured_output,
            openai_compat_context_tokens=openai_compat_context_tokens,
            openai_compat_max_output_tokens=openai_compat_max_output_tokens,
        )
