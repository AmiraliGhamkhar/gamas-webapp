"""Credential removal at the provider-request boundary (prompt text only).
"""

from __future__ import annotations

import os
import re

from ..config import Settings
from ..logging_config import collect_configured_secrets

# Credential-bearing values in user-supplied material are removed at the one
# provider-request boundary. This is deliberately a technical-secret filter,
# not a content-sensitivity classifier: names, case narratives, emails and
# ordinary educational text are otherwise passed through unchanged.
_PROMPT_SECRET_ENV_NAME_RE = re.compile(
    r"(?:^|_)(?:API[_-]?(?:KEY|HASH|TOKEN)|ACCESS[_-]?(?:KEY|TOKEN|KEY_ID)|"
    r"SECRET(?:[_-]ACCESS[_-]?KEY)?|PASSWORD|PASSWD|PASS|TOKEN|CREDENTIALS?|"
    r"AUTH(?:ORIZATION)?|PRIVATE[_-]?KEY|CLIENT[_-]?SECRET|KEY|"
    r"(?:DATABASE|DB|REDIS|POSTGRES|MYSQL|MONGO)[_-]?(?:URL|URI|DSN))$",
    re.IGNORECASE,
)
_PROMPT_CREDENTIAL_ASSIGNMENT_RE = re.compile(
    r"(?P<prefix>\b(?:[A-Z0-9_.-]+[_-])*(?:API[_-]?(?:KEY|HASH|TOKEN)|"
    r"ACCESS[_-]?(?:KEY|TOKEN|KEY_ID)|REFRESH[_-]?TOKEN|"
    r"SECRET(?:[_-]ACCESS[_-]?KEY)?|PASSWORD|PASSWD|PASS|TOKEN|CREDENTIALS?|"
    r"AUTH(?:ORIZATION)?|PRIVATE[_-]?KEY|CLIENT[_-]?SECRET|KEY|"
    r"(?:DATABASE|DB|REDIS|POSTGRES|MYSQL|MONGO)[_-]?(?:URL|URI|DSN))\b"
    r"""\s*[:=]\s*)(?P<value>"[^"\r\n]*"|'[^'\r\n]*'|[^\s,;]+)""",
    re.IGNORECASE,
)
_PROMPT_SECRET_TOKEN_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._~+/=-]{8,}|"
    r"sk-(?:nry-|or-v1-)?[A-Za-z0-9_-]{16,}|"
    r"AIza[0-9A-Za-z_-]{20,}|"
    r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{10,}|"
    r"A(?:KIA|SIA)[0-9A-Z]{16})",
    re.IGNORECASE,
)


#: A value is only treated as a credential when it looks like one. Without this
#: guard an ordinary word sitting in a secret-named environment variable
#: (``LOGIN_PASS=test``) would be replaced everywhere it occurs in the lecture
#: text, which is a silent content edit rather than a secret removal.
_CREDENTIAL_VALUE_MIN_CHARS = 12


_CONNECTION_STRING_RE = re.compile(r"^[a-z][a-z0-9+.-]*://\S+$", re.IGNORECASE)


def _looks_like_credential_value(value: str) -> bool:
    """True for token/password-shaped values, false for plain words and labels.

    A credential carries a digit, a connection-string scheme, ZWNJ or non-ASCII
    text, or is long enough that no ordinary dictionary word matches it.
    ``"str"``, ``"test"``, ``"student_id"``-style identifiers and a bare ``key``
    label therefore survive, while ``hunter2``, ``generic-api-secret-123`` and
    ``postgres://service:db-secret@host/db`` are still removed.
    """
    candidate = value.strip().strip("\"'")
    if not candidate:
        return False
    if any(char.isdigit() for char in candidate):
        return True
    if any(char in candidate for char in "\u200c\u200d") or any(
        not char.isascii() for char in candidate
    ):
        return True
    if _CONNECTION_STRING_RE.match(candidate):
        return True
    return len(candidate) >= _CREDENTIAL_VALUE_MIN_CHARS


def _prompt_secret_values(settings: Settings) -> tuple[str, ...]:
    """Configured credentials plus secret-named environment values, longest first.

    Configured provider secrets are always removed: they are known credentials
    whatever their shape. Environment values are removed only when
    their *name* says secret **and** their value looks like one.
    """
    values = set(collect_configured_secrets(settings))
    for name, raw_value in os.environ.items():
        value = raw_value.strip()
        if (
            _PROMPT_SECRET_ENV_NAME_RE.search(name)
            and len(value) >= 4
            and _looks_like_credential_value(value)
        ):
            values.add(value)
    return tuple(sorted(values, key=len, reverse=True))


def _sanitize_prompt_text(text: str, settings: Settings) -> str:
    """Remove credential values without classifying or masking lesson content."""
    sanitized = str(text or "")
    for secret in _prompt_secret_values(settings):
        sanitized = sanitized.replace(secret, "[REDACTED]")
    sanitized = _PROMPT_SECRET_TOKEN_RE.sub("[REDACTED]", sanitized)
    return _PROMPT_CREDENTIAL_ASSIGNMENT_RE.sub(
        lambda match: (
            match.group("prefix") + "[REDACTED]"
            if _looks_like_credential_value(match.group("value"))
            else match.group(0)
        ),
        sanitized,
    )
