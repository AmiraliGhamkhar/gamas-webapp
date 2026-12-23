"""Server-side audio/video -> transcript -> booklet workflow.

The package owns:

* :mod:`gamas.asr.models` - provider-neutral transcript structures.
* :mod:`gamas.asr.errors` - typed errors with safe, user-facing messages.
* :mod:`gamas.asr.storage` - owner-scoped private storage + resumable assembly.
* :mod:`gamas.asr.health` - shared provider health/cooldown view.
* :mod:`gamas.asr.routing` - whole-job provider selection (weights/eligibility).
* :mod:`gamas.asr.adapters` - provider adapters (TinyASR/Deepgram/Speechmatics).
* :mod:`gamas.asr.db` - durable rows for uploads, attempts, audio assets, health.
* :mod:`gamas.asr.service` - resumable upload lifecycle and admission.
* :mod:`gamas.asr.local` / :mod:`gamas.asr.tinyasr_runner` - the local model.
* :mod:`gamas.asr.jobs` - the durable ``media_transcription`` job handler.

Provider secrets live only in :mod:`gamas.settings` and are never logged,
serialized, or sent to the browser. External transfer additionally requires an
explicit per-request user consent record.
"""

from __future__ import annotations

from .adapters import (
    BaseProviderAdapter,
    DeepgramAdapter,
    LocalTinyASRAdapter,
    SpeechmaticsAdapter,
)
from .errors import (
    AmbiguousOutcomeError,
    AsrError,
    ConsentRequiredError,
    ProviderIneligibleError,
    ProviderNotConfiguredError,
    TranscriptionFailedError,
)
from .health import ProviderHealthStore
from .models import (
    Paragraph,
    ProviderResult,
    SpeakerTurn,
    Transcript,
    Word,
    normalize_language,
)
from .routing import (
    ProviderCandidate,
    choose_provider,
    eligible_providers,
    is_external,
)
from .service import MediaTranscriptionService
from .storage import MediaStorage
from .db import AsrRepository

__all__ = [
    "AsrRepository",
    "AmbiguousOutcomeError",
    "AsrError",
    "ConsentRequiredError",
    "DeepgramAdapter",
    "LocalTinyASRAdapter",
    "MediaStorage",
    "MediaTranscriptionService",
    "Paragraph",
    "BaseProviderAdapter",
    "ProviderHealthStore",
    "ProviderIneligibleError",
    "ProviderNotConfiguredError",
    "ProviderResult",
    "ProviderCandidate",
    "choose_provider",
    "eligible_providers",
    "is_external",
    "SpeakerTurn",
    "SpeechmaticsAdapter",
    "Transcript",
    "TranscriptionFailedError",
    "Word",
    "normalize_language",
]
