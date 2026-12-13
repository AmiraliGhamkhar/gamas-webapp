"""Environment parsing primitives shared by every settings domain.

These are the *only* places that turn an environment string into a typed
value, so the parsing rules (blank means default, ``int(float(...))``, the
``math.isfinite`` guard, minimum/maximum clamps and the truthy set) are stated
once. They read ``os.environ`` directly and never raise: an unparsable value
falls back to the default and the startup ``check()`` reports the mistake.

``PROJECT_DIR`` lives here because every relative path is anchored to it.
"""

from __future__ import annotations

import dataclasses
import math
import os
from dataclasses import dataclass
from pathlib import Path

#: The truthy spellings accepted by every boolean setting.
TRUTHY = {"1", "true", "yes", "on"}

#: Project directory: the folder that contains the ``gamas`` package. This
#: module lives at ``gamas/settings/primitives.py``, hence three parents; it is
#: defined exactly once and re-exported by ``gamas.config``.
PROJECT_DIR = Path(__file__).resolve().parent.parent.parent


@dataclass(frozen=True, slots=True)
class EnvMode:
    """Which entry point is reading the environment.

    ``worker`` is the historical ``from_env`` behaviour. ``web`` is the same
    parse followed by the web-only *fatal* validation (``from_web_env`` turns
    every non-advisory diagnostic into a ``ValueError``).

    No setting is parsed differently between the two today — both entry points
    share ``from_env`` — so this is deliberately a single explicit flag rather
    than a second parse path. It exists so that a future web-only or
    worker-only default has one documented home.
    """

    web: bool = False


#: The mode each entry point parses with. Constructed once, immutable.
WORKER_ENV = EnvMode(web=False)
WEB_ENV = EnvMode(web=True)


class Primitives:
    """The environment readers, bound to one :class:`EnvMode`."""

    __slots__ = ("mode",)

    def __init__(self, mode: EnvMode) -> None:
        self.mode = mode

    # -- raw readers -------------------------------------------------------
    @staticmethod
    def env(name: str, default: str = "") -> str:
        """One environment variable, stripped; blank means ``default``."""
        value = os.environ.get(name)
        return default if value is None or value.strip() == "" else value.strip()

    # -- typed readers -----------------------------------------------------
    def env_int(
        self, name: str, default: int, *, minimum: int = 1, maximum: int | None = None
    ) -> int:
        """An integer setting, clamped into ``[minimum, maximum]``.

        ``int(float(raw))`` is deliberate: ``"3.9"`` is accepted as ``3`` and an
        unparsable value silently falls back to ``default``.
        """
        raw = self.env(name, str(default))
        try:
            value = int(float(raw))
        except ValueError:
            value = default
        value = max(value, minimum)
        if maximum is not None:
            value = min(value, maximum)
        return value

    @staticmethod
    def plan_value(name: str, default: int) -> int:
        """Read one tariff value *without* clamping it.

        ``env_int`` clamps to its minimum, which turned ``PLAN_3_PRICE_TOMAN=0``
        into a 1-Toman price instead of a visible configuration error — the exact
        kind of silently-quoted number this project refuses elsewhere. The raw
        integer is kept here so ``billing._resolved`` can fall back to the
        canonical default *and* ``check()`` can report the mistake at startup.
        """
        raw = Primitives.env(name)
        if not raw:
            return default
        try:
            return int(float(raw))
        except ValueError:
            return default

    def env_float(
        self,
        name: str,
        default: float,
        *,
        minimum: float = 0.0,
        maximum: float | None = None,
    ) -> float:
        """A float setting; non-finite input falls back, then it is clamped."""
        raw = self.env(name, str(default))
        try:
            value = float(raw)
        except ValueError:
            value = default
        if not math.isfinite(value):
            value = default
        value = max(value, minimum)
        if maximum is not None:
            value = min(value, maximum)
        return value

    def env_bool(self, name: str, default: bool) -> bool:
        """A boolean setting; only :data:`TRUTHY` spellings are true."""
        raw = self.env(name, "1" if default else "0").strip().lower()
        return raw in TRUTHY

    # -- paths -------------------------------------------------------------
    @staticmethod
    def project_path(value: str | None, default: str) -> Path:
        """Anchor a configured path to the project directory."""
        raw = (value or default).strip()
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = PROJECT_DIR / path
        return path


#: Convenience functions matching the historical module-level helpers.
_DEFAULT_PRIMITIVES = Primitives(WORKER_ENV)


def _project_path(value: str | None, default: str) -> Path:
    """Anchor a configured path to the project directory."""
    return Primitives.project_path(value, default)


def _env(name: str, default: str = "") -> str:
    return Primitives.env(name, default)


def _env_int(name: str, default: int, *, minimum: int = 1, maximum: int | None = None) -> int:
    return _DEFAULT_PRIMITIVES.env_int(name, default, minimum=minimum, maximum=maximum)


def _plan_value(name: str, default: int) -> int:
    return Primitives.plan_value(name, default)


def _env_float(
    name: str,
    default: float,
    *,
    minimum: float = 0.0,
    maximum: float | None = None,
) -> float:
    return _DEFAULT_PRIMITIVES.env_float(
        name, default, minimum=minimum, maximum=maximum
    )


def _env_bool(name: str, default: bool) -> bool:
    return _DEFAULT_PRIMITIVES.env_bool(name, default)


def field_names(domain: type) -> tuple[str, ...]:
    """The attribute names one domain dataclass declares, in declaration order."""
    return tuple(item.name for item in dataclasses.fields(domain))
