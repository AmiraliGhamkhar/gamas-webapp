"""The domain map and the ``settings.<domain>`` accessors.

``Settings`` (in :mod:`gamas.config`) is the canonical, frozen, flat
configuration object: one field per setting, exactly the attributes it has
always had, so every call site — ``settings.note_concurrency``,
``dataclasses.replace(settings, ...)``, ``hash(settings)``,
``dataclasses.asdict(settings)`` — keeps working unchanged.

Each domain in this package is a small frozen dataclass with its own
``from_env`` parser (``gamas/settings/storage.py``, ``.../notes.py``, ...) and
is reachable from ``Settings`` as a typed view:

    settings.storage.db_path
    settings.payments.plan_values
    settings.notes.note_concurrency

The views are copied *from* ``Settings`` attribute by attribute, so a domain
can never hold a value that differs from the flat attribute it mirrors. The
split is therefore purely structural: there is one place where each value is
parsed (the domain) and one place where it is stored (``Settings``).
"""

from __future__ import annotations

from typing import Any

from .asr import AsrSettings
from .auth import AuthSettings
from .learning import LearningSettings
from .limits import LimitSettings
from .llm import LLMSettings
from .notes import NoteSettings
from .office import OfficeSettings
from .payments import PaymentSettings
from .presentation import PresentationSettings
from .raw_text import RawTextSettings
from .retention import RetentionSettings
from .storage import StorageSettings
from .support import SupportSettings
from .workers import WorkerSettings

#: Every domain dataclass, keyed by the view attribute it is exposed under.
DOMAINS: dict[str, type[Any]] = {
    "auth": AuthSettings,
    "asr": AsrSettings,
    "storage": StorageSettings,
    "limits": LimitSettings,
    "presentation": PresentationSettings,
    "notes": NoteSettings,
    "raw_text": RawTextSettings,
    "office": OfficeSettings,
    "payments": PaymentSettings,
    "learning": LearningSettings,
    "retention": RetentionSettings,
    "support": SupportSettings,
    "llm": LLMSettings,
    "workers": WorkerSettings,
}

#: Compatibility aliases: domain attribute -> historical flat attribute.
#:
#: A domain names a value the way its readers think about it, while the flat
#: ``Settings`` field keeps the historical name because call sites use it.
#: Empty today (``plan_values`` already matches); add an entry here rather than
#: renaming either side.
ALIASES: dict[str, dict[str, str]] = {}


class DomainViews:
    """``settings.<domain>`` accessors for the composed domain dataclasses.

    Every view is copied on access from the flat attributes, so it is always
    consistent with ``self`` (including after ``dataclasses.replace``) and costs
    one small object allocation — no I/O, no environment read.
    """

    @property
    def auth(self) -> AuthSettings:
        """Administrator allowlist."""
        return AuthSettings.from_settings(self, ALIASES.get("auth"))

    @property
    def asr(self) -> AsrSettings:
        """Server-side transcription providers: policy, credentials and ceilings."""
        return AsrSettings.from_settings(self, ALIASES.get("asr"))

    @property
    def storage(self) -> StorageSettings:
        """Database, temporary directory and logging destinations."""
        return StorageSettings.from_settings(self, ALIASES.get("storage"))

    @property
    def limits(self) -> LimitSettings:
        """Upload/admission ceilings, media deadlines and transfer concurrency."""
        return LimitSettings.from_settings(self, ALIASES.get("limits"))

    @property
    def presentation(self) -> PresentationSettings:
        """Presentation-slide ingestion and prepared-audio policy."""
        return PresentationSettings.from_settings(self, ALIASES.get("presentation"))

    @property
    def notes(self) -> NoteSettings:
        """Note-provider routing/credentials plus the booklet knobs."""
        return NoteSettings.from_settings(self, ALIASES.get("notes"))

    @property
    def raw_text(self) -> RawTextSettings:
        """Raw-text delivery fallback."""
        return RawTextSettings.from_settings(self, ALIASES.get("raw_text"))

    @property
    def office(self) -> OfficeSettings:
        """Free Office workflows."""
        return OfficeSettings.from_settings(self, ALIASES.get("office"))

    @property
    def payments(self) -> PaymentSettings:
        """Card-payment surface and tariff overrides."""
        return PaymentSettings.from_settings(self, ALIASES.get("payments"))

    @property
    def learning(self) -> LearningSettings:
        """Quiz/learning loop."""
        return LearningSettings.from_settings(self, ALIASES.get("learning"))

    @property
    def retention(self) -> RetentionSettings:
        """Retention sweeps and the per-user artifact cap."""
        return RetentionSettings.from_settings(self, ALIASES.get("retention"))

    @property
    def support(self) -> SupportSettings:
        """Support-ticket admission."""
        return SupportSettings.from_settings(self, ALIASES.get("support"))

    @property
    def llm(self) -> LLMSettings:
        """Provider capacity, quotas and transport bounds."""
        return LLMSettings.from_settings(self, ALIASES.get("llm"))

    @property
    def workers(self) -> WorkerSettings:
        """Durable job queue: lease, heartbeat, retry and admission."""
        return WorkerSettings.from_settings(self, ALIASES.get("workers"))
