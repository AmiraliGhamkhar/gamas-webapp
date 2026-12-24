"""Non-blocking provider capacity, per-provider quotas and transport bounds.

Parsed once from the environment by :meth:`LLMSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

from dataclasses import dataclass

from .constants import (
    DEFAULT_LLM_FALLBACK_MAX_IN_FLIGHT,
    DEFAULT_LLM_PRIMARY_MAX_IN_FLIGHT,
    DEFAULT_LLM_SLOT_WAIT_TIMEOUT_SECONDS,
)
from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin


@dataclass(frozen=True, slots=True)
class LLMSettings(DomainFieldsMixin):
    """Non-blocking provider capacity, per-provider quotas and transport bounds."""

    llm_primary_max_in_flight: int = DEFAULT_LLM_PRIMARY_MAX_IN_FLIGHT
    llm_fallback_max_in_flight: int = DEFAULT_LLM_FALLBACK_MAX_IN_FLIGHT
    llm_slot_wait_timeout: float = DEFAULT_LLM_SLOT_WAIT_TIMEOUT_SECONDS
    avalai_rpm_limit: int = 35
    avalai_tpm_limit: int = 750_000
    avalai_rpd_limit: int = 0
    avalai_max_in_flight: int = 3
    gemini_rpm_limit: int = 0
    gemini_tpm_limit: int = 0
    gemini_rpd_limit: int = 0
    gemini_max_in_flight: int = 1
    openrouter_rpm_limit: int = 10
    openrouter_tpm_limit: int = 0
    openrouter_rpd_limit: int = 15
    openrouter_max_in_flight: int = 1
    openai_compatible_rpm_limit: int = 0
    openai_compatible_tpm_limit: int = 0
    openai_compatible_rpd_limit: int = 0
    openai_compatible_max_in_flight: int = 2
    llm_token_estimation_chars_per_token: float = 1.5
    llm_connector_limit: int = 32
    llm_connector_limit_per_host: int = 8
    llm_connector_ttl_dns_cache: int = 300
    llm_connector_keepalive: int = 300
    llm_prewarm: bool = True

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> LLMSettings:
        """Parse the llm settings from the environment."""
        llm_primary_max_in_flight = (
            primitives.env_int(
                "LLM_PRIMARY_MAX_IN_FLIGHT",
                DEFAULT_LLM_PRIMARY_MAX_IN_FLIGHT,
                minimum=1,
                maximum=64,
            )
        )
        llm_fallback_max_in_flight = (
            primitives.env_int(
                "LLM_FALLBACK_MAX_IN_FLIGHT",
                DEFAULT_LLM_FALLBACK_MAX_IN_FLIGHT,
                minimum=1,
                maximum=64,
            )
        )
        llm_slot_wait_timeout = (
            primitives.env_float(
                "LLM_SLOT_WAIT_TIMEOUT_SECONDS",
                DEFAULT_LLM_SLOT_WAIT_TIMEOUT_SECONDS,
                minimum=0.0,
                maximum=1800.0,
            )
        )
        avalai_rpm_limit = primitives.env_int("AVALAI_RPM_LIMIT", 35, minimum=0, maximum=10000)
        avalai_tpm_limit = primitives.env_int("AVALAI_TPM_LIMIT", 750000, minimum=0, maximum=100000000)
        avalai_rpd_limit = primitives.env_int("AVALAI_RPD_LIMIT", 0, minimum=0, maximum=1000000)
        avalai_max_in_flight = primitives.env_int("AVALAI_MAX_IN_FLIGHT", 3, minimum=1, maximum=64)
        gemini_rpm_limit = primitives.env_int("GEMINI_RPM_LIMIT", 0, minimum=0, maximum=10000)
        gemini_tpm_limit = primitives.env_int("GEMINI_TPM_LIMIT", 0, minimum=0, maximum=100000000)
        gemini_rpd_limit = primitives.env_int("GEMINI_RPD_LIMIT", 0, minimum=0, maximum=1000000)
        gemini_max_in_flight = primitives.env_int("GEMINI_MAX_IN_FLIGHT", 1, minimum=1, maximum=64)
        openrouter_rpm_limit = primitives.env_int("OPENROUTER_RPM_LIMIT", 10, minimum=0, maximum=10000)
        openrouter_tpm_limit = primitives.env_int("OPENROUTER_TPM_LIMIT", 0, minimum=0, maximum=100000000)
        openrouter_rpd_limit = primitives.env_int("OPENROUTER_RPD_LIMIT", 15, minimum=0, maximum=1000000)
        openrouter_max_in_flight = primitives.env_int("OPENROUTER_MAX_IN_FLIGHT", 1, minimum=1, maximum=64)
        openai_compatible_rpm_limit = primitives.env_int("OPENAI_COMPAT_RPM_LIMIT", 0, minimum=0, maximum=10000)
        openai_compatible_tpm_limit = primitives.env_int("OPENAI_COMPAT_TPM_LIMIT", 0, minimum=0, maximum=100000000)
        openai_compatible_rpd_limit = primitives.env_int("OPENAI_COMPAT_RPD_LIMIT", 0, minimum=0, maximum=1000000)
        openai_compatible_max_in_flight = primitives.env_int("OPENAI_COMPAT_MAX_IN_FLIGHT", 2, minimum=1, maximum=64)
        llm_token_estimation_chars_per_token = (
            primitives.env_float(
                "LLM_TOKEN_ESTIMATION_CHARS_PER_TOKEN", 1.5, minimum=0.5, maximum=8.0
            )
        )
        llm_connector_limit = primitives.env_int("LLM_CONNECTOR_LIMIT", 32, minimum=1)
        llm_connector_limit_per_host = (
            primitives.env_int(
                "LLM_CONNECTOR_LIMIT_PER_HOST", 8, minimum=1
            )
        )
        llm_connector_ttl_dns_cache = (
            primitives.env_int(
                "LLM_CONNECTOR_TTL_DNS_CACHE", 300, minimum=0
            )
        )
        llm_connector_keepalive = primitives.env_int("LLM_CONNECTOR_KEEPALIVE", 300, minimum=0)
        llm_prewarm = primitives.env_bool("LLM_PREWARM", True)
        return cls(
            llm_primary_max_in_flight=llm_primary_max_in_flight,
            llm_fallback_max_in_flight=llm_fallback_max_in_flight,
            llm_slot_wait_timeout=llm_slot_wait_timeout,
            avalai_rpm_limit=avalai_rpm_limit,
            avalai_tpm_limit=avalai_tpm_limit,
            avalai_rpd_limit=avalai_rpd_limit,
            avalai_max_in_flight=avalai_max_in_flight,
            gemini_rpm_limit=gemini_rpm_limit,
            gemini_tpm_limit=gemini_tpm_limit,
            gemini_rpd_limit=gemini_rpd_limit,
            gemini_max_in_flight=gemini_max_in_flight,
            openrouter_rpm_limit=openrouter_rpm_limit,
            openrouter_tpm_limit=openrouter_tpm_limit,
            openrouter_rpd_limit=openrouter_rpd_limit,
            openrouter_max_in_flight=openrouter_max_in_flight,
            openai_compatible_rpm_limit=openai_compatible_rpm_limit,
            openai_compatible_tpm_limit=openai_compatible_tpm_limit,
            openai_compatible_rpd_limit=openai_compatible_rpd_limit,
            openai_compatible_max_in_flight=openai_compatible_max_in_flight,
            llm_token_estimation_chars_per_token=llm_token_estimation_chars_per_token,
            llm_connector_limit=llm_connector_limit,
            llm_connector_limit_per_host=llm_connector_limit_per_host,
            llm_connector_ttl_dns_cache=llm_connector_ttl_dns_cache,
            llm_connector_keepalive=llm_connector_keepalive,
            llm_prewarm=llm_prewarm,
        )
