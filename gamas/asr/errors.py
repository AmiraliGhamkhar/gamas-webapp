"""Typed ASR errors carrying a safe, user-facing Persian message.

None of these may embed provider secrets, raw audio, or transcript text beyond a
short, bounded snippet. The worker maps them to permanent vs. transient
outcomes; see :func:`gamas.job_worker.classify_job_exception`.
"""

from __future__ import annotations

from typing import Any


class AsrError(Exception):
    """Base class for all ASR workflow errors."""

    #: Stable, non-sensitive error code persisted to ``transcription_attempts``.
    error_code: str = "asr_error"
    #: Whether retrying the same provider is likely to help.
    transient: bool = True

    def __init__(
        self,
        message: str,
        *,
        error_code: str | None = None,
        safe_message: str | None = None,
        transient: bool | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code or self.error_code
        self.safe_message = safe_message or (
            "خطای پردازش صوت رخ داد. لطفاً بعداً دوباره تلاش کنید."
        )
        if transient is not None:
            self.transient = transient
        self.details: dict[str, Any] = dict(details or {})

    def to_safe(self) -> dict[str, Any]:
        """A JSON-serializable, non-sensitive view for logs and the database."""
        return {
            "error_code": self.error_code,
            "safe_message": self.safe_message,
            "transient": self.transient,
        }


class ProviderNotConfiguredError(AsrError):
    """No provider is enabled/configured for the request."""

    error_code = "provider_not_configured"
    transient = False
    default_message = "ارائه‌دهندهٔ تشخیص گفتار پیکربندی نشده است."

    def __init__(self, message: str | None = None, **kwargs: Any) -> None:
        super().__init__(
            message or self.default_message,
            safe_message=kwargs.pop("safe_message", self.default_message),
            transient=False,
            **kwargs,
        )


class ProviderIneligibleError(AsrError):
    """A provider cannot take this job (language/file/duration/capacity)."""

    error_code = "provider_ineligible"
    transient = False

    def __init__(self, provider: str, reason: str, **kwargs: Any) -> None:
        super().__init__(
            f"provider {provider} ineligible: {reason}",
            safe_message=kwargs.pop(
                "safe_message", "این ارائه‌دهنده برای فایل انتخابی در دسترس نیست."
            ),
            transient=False,
            details={"provider": provider, "reason": reason, **(kwargs.pop("details", {}) or {})},
        )


class ConsentRequiredError(AsrError):
    """External transfer refused: no recorded user authorization."""

    error_code = "consent_required"
    transient = False

    def __init__(self, provider: str | None = None, **kwargs: Any) -> None:
        super().__init__(
            f"external transfer consent required"
            + (f" for {provider}" if provider else ""),
            safe_message=kwargs.pop(
                "safe_message",
                "انتقال فایل به ارائه‌دهندهٔ خارجی نیازمند تأیید صریح شماست.",
            ),
            transient=False,
            details={"provider": provider} if provider else {},
        )


class TranscriptionFailedError(AsrError):
    """The provider returned a definitive failure (auth/quota/unsupported)."""

    error_code = "transcription_failed"
    transient = False


class MediaStorageError(AsrError):
    """A resumable-upload / audio-asset storage operation failed."""

    error_code = "media_storage_error"
    transient = False


class AmbiguousOutcomeError(AsrError):
    """Request finished with no verifiable terminal state (network cut, etc.).

    The job must NOT be silently resubmitted: that risks a duplicate charge or a
    double external transfer. The workflow waits for the provider-confirmed
    state or falls back only after the configured ambiguity timeout.
    """

    error_code = "ambiguous_outcome"
    transient = True

    def __init__(self, provider: str, *, request_id: str | None = None, **kwargs: Any) -> None:
        super().__init__(
            f"ambiguous outcome from {provider}"
            + (f" (request_id={request_id})" if request_id else ""),
            safe_message=kwargs.pop(
                "safe_message",
                "نتیجهٔ پردازش در پایان پاسخ تأیید نشد؛ درخواست تکراری ارسال نمی‌شود.",
            ),
            details={"provider": provider, "request_id": request_id, **(kwargs.pop("details", {}) or {})},
        )
