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
        payment_bank_name = primitives.env("PAYMENT_BANK_NAME")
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
            plan_values=plan_values,
        )
