"""The manual card-payment surface and the tariff overrides.

Parsed once from the environment by :meth:`PaymentSettings.from_env` and composed
into :class:`gamas.config.Settings`."""

from __future__ import annotations

import re

from dataclasses import dataclass, field
from pathlib import Path

from .constants import PLAN_ENV_FIELDS
from .primitives import EnvMode, Primitives
from .views import DomainFieldsMixin

#: Checkout methods the web wallet can offer, in display order.
PAYMENT_METHOD_CHOICES: tuple[str, ...] = ("gateway", "card")
PAYMENT_METHODS_DEFAULT: tuple[str, ...] = PAYMENT_METHOD_CHOICES


def parse_payment_methods(raw: str) -> tuple[str, ...]:
    """``PAYMENT_METHODS`` as an ordered tuple of known slugs.

    Unknown tokens are ignored; an unset or wholly invalid value keeps both
    methods (each still needs its own configuration to become available).
    ``none`` explicitly disables every checkout method.
    """
    tokens = [token.strip().lower() for token in re.split(r"[\s,]+", raw or "") if token.strip()]
    if tokens == ["none"]:
        return ()
    chosen = tuple(slug for slug in PAYMENT_METHOD_CHOICES if slug in tokens)
    return chosen or PAYMENT_METHODS_DEFAULT


def normalize_sheba(raw: str) -> str:
    """``IR`` + 24 digits, or ``""`` when the configured value is not a SHEBA."""
    compact = re.sub(r"[\s-]", "", raw or "").upper()
    if compact and not compact.startswith("IR"):
        compact = f"IR{compact}"
    return compact if re.fullmatch(r"IR\d{24}", compact) else ""


@dataclass(frozen=True, slots=True)
class PaymentSettings(DomainFieldsMixin):
    """The manual card-payment surface and the tariff overrides."""

    payment_card_number: str
    payment_card_holder: str
    payment_bank_name: str
    receipt_dir: Path
    receipt_retention_days: int
    max_payment_receipt_bytes: int
    transcript_retention_days: int
    payment_sheba: str = ""
    payment_methods: tuple[str, ...] = PAYMENT_METHODS_DEFAULT
    plan_values: dict[str, int] = field(default_factory=dict, compare=False)

    @classmethod
    def from_env(cls, primitives: Primitives, mode: EnvMode) -> PaymentSettings:
        """Parse the payments settings from the environment."""
        plan_values = {
            attribute: primitives.plan_value(name, default)
            for name, attribute, default in PLAN_ENV_FIELDS
        }
        payment_card_number = re.sub(r"\D", "", primitives.env("PAYMENT_CARD_NUMBER"))[-16:]
        payment_card_holder = primitives.env("PAYMENT_CARD_HOLDER")
        # ``PAYMENT_CARD_BANK`` is the card-to-card name; the older
        # ``PAYMENT_BANK_NAME`` keeps working when it is unset.
        payment_bank_name = primitives.env("PAYMENT_CARD_BANK") or primitives.env("PAYMENT_BANK_NAME")
        payment_sheba = normalize_sheba(primitives.env("PAYMENT_SHEBA"))
        payment_methods = parse_payment_methods(primitives.env("PAYMENT_METHODS"))
        receipt_dir = primitives.project_path(primitives.env("RECEIPT_DIR"), "data/receipts")
        receipt_retention_days = primitives.env_int("RECEIPT_RETENTION_DAYS", 90, minimum=1)
        max_payment_receipt_bytes = primitives.env_int("MAX_PAYMENT_RECEIPT_BYTES", 5 * 1024 * 1024, minimum=1024)
        transcript_retention_days = (
            primitives.env_int(
                "TRANSCRIPT_RETENTION_DAYS", 0, minimum=0, maximum=3650
            )
        )
        return cls(
            payment_card_number=payment_card_number,
            payment_card_holder=payment_card_holder,
            payment_bank_name=payment_bank_name,
            receipt_dir=receipt_dir,
            receipt_retention_days=receipt_retention_days,
            max_payment_receipt_bytes=max_payment_receipt_bytes,
            transcript_retention_days=transcript_retention_days,
            payment_sheba=payment_sheba,
            payment_methods=payment_methods,
            plan_values=plan_values,
        )
