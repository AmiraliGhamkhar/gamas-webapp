"""Tariff catalog, manual card-to-card payments, and online gateway orders (SRP / B7)."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import secrets
import sqlite3
from typing import Any

from .billing import SECONDS_PER_HOUR, plan_row_seconds, purchase_validity_days
from .credits import credits_to_seconds, seconds_to_credits
from .db_core import OpenPaymentError, PaymentSnapshotError, _rows, iso

logger = logging.getLogger("gamas.db.payments")

#: Default TTL for an unpaid online gateway session before it auto-expires.
GATEWAY_ORDER_TTL_MINUTES = 20


def _plan_amounts(plan: dict[str, Any]) -> tuple[int, float]:
    """``(credits, hours)`` for a catalog row; ``credits`` wins over legacy ``hours``.

    ``hours`` is kept consistent (credits * 6 / 3600) for older readers of the
    ``plans`` table; new orders snapshot ``credits`` * 6 ledger seconds.
    """
    raw_credits = plan.get("credits")
    if raw_credits is not None and int(raw_credits) > 0:
        credits = int(raw_credits)
    else:
        credits = seconds_to_credits(round(float(plan["hours"]) * SECONDS_PER_HOUR))
    if credits <= 0:
        raise ValueError(f"plan {plan.get('code')!r} grants no credits")
    return credits, credits_to_seconds(credits) / SECONDS_PER_HOUR


class PaymentsRepository:
    """Plans, manual receipts, and server-verified web payments."""

    def __init__(self, core: Any, _dep_referrals: Any = None) -> None:
        """Bind this slice to the shared core and its siblings.

        The core supplies the connection, the ``BEGIN IMMEDIATE``
        transaction, the write lock and the clock; sibling repositories
        are injected so this module never reaches for the composed
        facade.
        """
        self._core = core
        self._dep_referrals = _dep_referrals

    _PAYMENT_COLUMNS = (
        "payment_id, user_id, plan_code, status, receipt_path, created_at, "
        "reviewed_at, reviewed_by, purchased_seconds, purchased_price, "
        "purchased_validity_days, review_reason, receipt_hash, "
        "payment_channel, gateway_provider, gateway_authority, gateway_ref_id, "
        "gateway_card_pan, gateway_card_hash, gateway_fee_rial, amount_rial, "
        "currency, idempotency_key, callback_token, expires_at, verified_at, "
        "gateway_status_code, receipt_reference, receipt_card_last4, "
        "receipt_paid_at, receipt_submitted_at, resubmission_of, "
        "(SELECT l.id FROM ledger l WHERE l.payment_id = payments.payment_id "
        "AND l.kind = 'credit') AS credit_ledger_id"
    )

    async def sync_plans(
        self, catalog: list[dict[str, Any]], *, full_sync: bool = False
    ) -> None:
        """Upsert standard plans; only a full catalog sync retires omissions.

        Custom plans are protected by every statement. Retirement only flips
        ``active`` on obsolete standard rows, preserving their foreign-key
        references from payment history and all immutable purchase snapshots.
        """
        codes: list[str] = []
        async with self._core._transaction():
            for plan in catalog:
                code = str(plan["code"])
                sale_price = int(plan["price"])
                raw_original_price = plan.get("original_price")
                if raw_original_price is None:
                    raw_original_price = plan.get("original_price_toman")
                original_price = (
                    sale_price if raw_original_price is None else int(raw_original_price)
                )
                credits, hours = _plan_amounts(plan)
                codes.append(code)
                await self._core.db.execute(
                    "INSERT INTO plans(code, hours, credits, price, validity_days, is_custom, "
                    "active, original_price) "
                    "VALUES (?, ?, ?, ?, ?, 0, 1, ?) "
                    "ON CONFLICT(code) DO UPDATE SET hours = excluded.hours, "
                    "credits = excluded.credits, "
                    "price = excluded.price, validity_days = excluded.validity_days, "
                    "original_price = excluded.original_price, active = 1 "
                    "WHERE is_custom = 0",
                    (
                        code,
                        hours,
                        credits,
                        sale_price,
                        plan["validity_days"],
                        original_price,
                    ),
                )
            if full_sync:
                if codes:
                    placeholders = ",".join("?" for _ in codes)
                    await self._core.db.execute(
                        f"UPDATE plans SET active = 0 WHERE is_custom = 0 "
                        f"AND code NOT IN ({placeholders})",
                        tuple(codes),
                    )
                else:
                    await self._core.db.execute(
                        "UPDATE plans SET active = 0 WHERE is_custom = 0"
                    )

    async def current_plan(self, user_id: int) -> dict[str, Any] | None:
        """The user's current plan: the latest *approved* payment + its tariff.

        The returned dict carries ``code``, ``credits`` (the purchased pack,
        floored to whole credits), the deprecated ``hours``, ``price``,
        ``original_price``, ``validity_days`` and ``purchased_at``. Returns
        ``None`` when the user has never approved a payment.
        """
        rows = await _rows(
            self._core.read_db,
            """
            SELECT p.plan_code,
                   p.purchased_seconds, p.purchased_price, p.purchased_validity_days,
                   p.created_at, p.reviewed_at,
                   pl.hours AS plan_hours, pl.price AS plan_price,
                   pl.original_price AS plan_original_price,
                   pl.validity_days AS plan_validity_days
            FROM payments p
            LEFT JOIN plans pl ON pl.code = p.plan_code
            WHERE p.user_id = ? AND p.status = 'approved'
            ORDER BY p.payment_id DESC LIMIT 1
            """,
            (int(user_id),),
        )
        if not rows:
            return None
        row = dict(rows[0])
        purchased_seconds = row.get("purchased_seconds")
        if purchased_seconds is None and row.get("plan_hours") is not None:
            purchased_seconds = int(round(float(row["plan_hours"]) * 3600))
        hours = (
            int(round(int(purchased_seconds) / 3600))
            if purchased_seconds is not None
            else row.get("plan_hours")
        )
        purchased_price = row.get("purchased_price")
        if purchased_price is None:
            purchased_price = row.get("plan_price")
        purchased_validity_days = row.get("purchased_validity_days")
        if purchased_validity_days is None:
            purchased_validity_days = row.get("plan_validity_days")
        purchased_validity_days = purchase_validity_days(
            row.get("plan_code"), purchased_validity_days
        )
        original_price = row.get("plan_original_price")
        return {
            "code": row.get("plan_code"),
            "credits": (
                seconds_to_credits(int(purchased_seconds))
                if purchased_seconds is not None
                else None
            ),
            "hours": hours,
            "price": int(purchased_price) if purchased_price is not None else None,
            "original_price": int(original_price) if original_price is not None else None,
            "validity_days": purchased_validity_days,
            "purchased_at": row.get("reviewed_at") or row.get("created_at"),
        }

    async def plans(self) -> list[dict[str, Any]]:
        rows = await _rows(
            self._core.read_db,
            "SELECT code, hours, credits, price, original_price, validity_days, is_custom, active "
            "FROM plans WHERE active = 1 ORDER BY price",
        )
        return [dict(row) for row in rows]

    async def plan(self, code: str) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            "SELECT code, hours, credits, price, original_price, validity_days, is_custom, active "
            "FROM plans WHERE code = ? AND active = 1",
            (code,),
        )
        return dict(rows[0]) if rows else None

    async def _expire_stale_gateway_orders_tx(
        self, now_dt: datetime, *, user_id: int | None = None
    ) -> int:
        """Mark expired unpaid gateway orders as ``expired`` inside a write transaction."""
        now_iso = iso(now_dt)
        user_clause = "AND user_id = ? " if user_id is not None else ""
        params: tuple[Any, ...] = (now_iso, now_iso)
        if user_id is not None:
            params += (int(user_id),)
        cursor = await self._core.db.execute(
            "UPDATE payments SET status = 'expired', reviewed_at = ?, "
            "review_reason = COALESCE(review_reason, 'gateway session expired') "
            "WHERE payment_channel = 'gateway' "
            "AND status IN ('pending', 'processing') "
            "AND expires_at IS NOT NULL AND julianday(expires_at) <= julianday(?) "
            f"{user_clause}",
            params,
        )
        return max(0, int(cursor.rowcount or 0))

    async def expire_stale_gateway_payments(self, *, user_id: int | None = None) -> int:
        """Expire unpaid gateway sessions whose ``expires_at`` has passed."""
        async with self._core._transaction():
            return await self._expire_stale_gateway_orders_tx(self._core._now(), user_id=user_id)

    async def create_payment(self, user_id: int, plan_code: str) -> int:
        async with self._core._transaction():
            now_dt = self._core._now()
            await self._expire_stale_gateway_orders_tx(now_dt, user_id=user_id)
            open_rows = await _rows(
                self._core.db,
                "SELECT payment_id, plan_code, payment_channel FROM payments "
                "WHERE user_id = ? AND status IN ('pending','awaiting_payment','pending_review','processing') "
                "ORDER BY payment_id LIMIT 1",
                (user_id,),
            )
            if open_rows:
                if str(open_rows[0][2]) == "manual" and str(open_rows[0][1]) == plan_code:
                    return int(open_rows[0][0])
                raise OpenPaymentError(str(open_rows[0][1]))
            plan = await _rows(
                self._core.db,
                "SELECT hours, price, validity_days, credits FROM plans "
                "WHERE code = ? AND active = 1 AND price > 0",
                (plan_code,),
            )
            if not plan:
                raise ValueError(f"plan {plan_code} is not on sale")
            hours, price, validity_days, plan_credits = plan[0]
            seconds = plan_row_seconds(plan_credits, hours)
            cursor = await self._core.db.execute(
                "INSERT INTO payments(user_id, plan_code, status, created_at, "
                "purchased_seconds, purchased_price, purchased_validity_days, payment_channel) "
                "VALUES (?, ?, 'awaiting_payment', ?, ?, ?, ?, 'manual')",
                (
                    user_id,
                    plan_code,
                    iso(now_dt),
                    seconds,
                    int(price),
                    validity_days,
                ),
            )
            payment_id = int(cursor.lastrowid or 0)
        logger.info(
            "payment state transition payment_id=%s plan_code=%s status=awaiting_payment",
            payment_id,
            plan_code,
        )
        return payment_id

    # ------------------------------------------------- Web Gateway Order Lifecycle
    async def create_gateway_order(
        self,
        user_id: int,
        plan_code: str,
        *,
        provider: str,
        idempotency_key: str | None = None,
        ttl_minutes: int = GATEWAY_ORDER_TTL_MINUTES,
    ) -> tuple[dict[str, Any], bool]:
        """Create or replay an authoritative ``gateway`` order before calling the provider.

        Returns ``(payment_row, reused)`` where ``reused`` is ``True`` when an
        existing order matched ``idempotency_key`` or an active ``processing``
        order for the same ``plan_code`` is still valid.
        Raises :class:`OpenPaymentError` if the user has an open order for a
        different plan or a manual receipt review in progress.
        """
        clean_key = (idempotency_key or "").strip()[:128] or None
        now_dt = self._core._now()
        now_iso = iso(now_dt)
        expires_iso = iso(now_dt + timedelta(minutes=max(5, int(ttl_minutes))))

        async with self._core._transaction():
            await self._expire_stale_gateway_orders_tx(now_dt, user_id=user_id)

            if clean_key is not None:
                idem_rows = await _rows(
                    self._core.db,
                    f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
                    "WHERE user_id = ? AND idempotency_key = ?",
                    (int(user_id), clean_key),
                )
                if idem_rows:
                    existing = dict(idem_rows[0])
                    if (
                        str(existing["plan_code"]) != str(plan_code)
                        or existing.get("payment_channel") != "gateway"
                    ):
                        raise ValueError("idempotency_key_plan_mismatch")
                    return existing, True

            open_rows = await _rows(
                self._core.db,
                f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
                "WHERE user_id = ? AND status IN ('pending','awaiting_payment','pending_review','processing') "
                "ORDER BY payment_id DESC LIMIT 1",
                (int(user_id),),
            )
            if open_rows:
                open_order = dict(open_rows[0])
                if (
                    open_order.get("payment_channel") == "gateway"
                    and str(open_order.get("plan_code")) == str(plan_code)
                    and str(open_order.get("gateway_provider") or provider) == str(provider)
                    and open_order.get("status") in {"pending", "processing"}
                ):
                    return open_order, True
                raise OpenPaymentError(str(open_order["plan_code"]))

            plan_rows = await _rows(
                self._core.db,
                "SELECT hours, price, validity_days, credits FROM plans "
                "WHERE code = ? AND active = 1 AND price > 0",
                (plan_code,),
            )
            if not plan_rows:
                raise ValueError(f"plan {plan_code} is not on sale")

            hours, price_toman, validity_days, plan_credits = plan_rows[0]
            price_int = int(price_toman)
            amount_rial = price_int * 10
            seconds = plan_row_seconds(plan_credits, hours)
            if seconds <= 0 or price_int <= 0 or amount_rial <= 0:
                raise ValueError(f"invalid plan pricing for {plan_code}")

            callback_token = secrets.token_urlsafe(24)
            cursor = await self._core.db.execute(
                "INSERT INTO payments("
                "user_id, plan_code, status, created_at, "
                "purchased_seconds, purchased_price, purchased_validity_days, "
                "payment_channel, gateway_provider, amount_rial, currency, "
                "idempotency_key, callback_token, expires_at"
                ") VALUES (?, ?, 'pending', ?, ?, ?, ?, 'gateway', ?, ?, 'IRR', ?, ?, ?)",
                (
                    int(user_id),
                    str(plan_code),
                    now_iso,
                    seconds,
                    price_int,
                    validity_days,
                    str(provider),
                    amount_rial,
                    clean_key,
                    callback_token,
                    expires_iso,
                ),
            )
            payment_id = int(cursor.lastrowid or 0)
            created_rows = await _rows(
                self._core.db,
                f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ?",
                (payment_id,),
            )
            created = dict(created_rows[0])

        logger.info(
            "gateway order created payment_id=%s user_id=%s plan_code=%s amount_toman=%s provider=%s",
            created["payment_id"],
            user_id,
            plan_code,
            created["purchased_price"],
            provider,
        )
        return created, False

    async def attach_gateway_session(
        self,
        payment_id: int,
        *,
        provider: str,
        authority: str,
        fee_rial: int | None = None,
    ) -> dict[str, Any]:
        """Persist the gateway's session authority and move ``pending`` -> ``processing``."""
        async with self._core._transaction():
            rows = await _rows(
                self._core.db,
                f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ?",
                (int(payment_id),),
            )
            if not rows:
                raise ValueError("payment not found")
            current = dict(rows[0])
            if current.get("payment_channel") != "gateway":
                raise ValueError("not a gateway payment")
            if (
                current["status"] == "processing"
                and current.get("gateway_authority") == authority
                and current.get("gateway_provider") == provider
            ):
                return current
            if current["status"] != "pending":
                raise ValueError(f"cannot attach gateway session in status {current['status']}")
            await self._core.db.execute(
                "UPDATE payments SET status = 'processing', gateway_provider = ?, "
                "gateway_authority = ?, gateway_fee_rial = ? "
                "WHERE payment_id = ? AND payment_channel = 'gateway' AND status = 'pending'",
                (str(provider), str(authority), fee_rial, int(payment_id)),
            )
            updated = await _rows(
                self._core.db,
                f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ?",
                (int(payment_id),),
            )
            result = dict(updated[0])
        logger.info(
            "gateway session attached payment_id=%s provider=%s status=processing",
            payment_id,
            provider,
        )
        return result

    async def fail_gateway_order_init(
        self,
        payment_id: int,
        *,
        reason: str,
        status_code: str | None = None,
    ) -> None:
        """Close a ``pending`` gateway order as ``failed`` when session request fails."""
        now_iso = iso(self._core._now())
        async with self._core._transaction():
            await self._core.db.execute(
                "UPDATE payments SET status = 'failed', reviewed_at = ?, "
                "review_reason = ?, gateway_status_code = ? "
                "WHERE payment_id = ? AND payment_channel = 'gateway' AND status = 'pending'",
                (now_iso, reason[:300], (status_code or "")[:64] or None, int(payment_id)),
            )
        logger.info("gateway order init failed payment_id=%s code=%s", payment_id, status_code)

    async def cancel_gateway_payment(self, payment_id: int, user_id: int) -> bool:
        """Allow the owner to cancel an unverified ``pending`` or ``processing`` web order."""
        now_iso = iso(self._core._now())
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "UPDATE payments SET status = 'cancelled', reviewed_at = ?, "
                "reviewed_by = ?, review_reason = 'cancelled by user' "
                "WHERE payment_id = ? AND user_id = ? AND payment_channel = 'gateway' "
                "AND status IN ('pending', 'processing') AND verified_at IS NULL",
                (now_iso, int(user_id), int(payment_id), int(user_id)),
            )
            changed = bool(cursor.rowcount)
        if changed:
            logger.info("gateway payment cancelled payment_id=%s user_id=%s", payment_id, user_id)
        return changed

    async def gateway_payment_by_authority(
        self, provider: str, authority: str
    ) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
            "WHERE payment_channel = 'gateway' AND gateway_provider = ? AND gateway_authority = ?",
            (str(provider), str(authority)),
        )
        return dict(rows[0]) if rows else None

    async def gateway_payment_by_callback_token(
        self, callback_token: str
    ) -> dict[str, Any] | None:
        clean = str(callback_token or "").strip()
        if not clean:
            return None
        rows = await _rows(
            self._core.read_db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
            "WHERE payment_channel = 'gateway' AND callback_token = ?",
            (clean,),
        )
        return dict(rows[0]) if rows else None

    async def settle_gateway_payment_verified(
        self,
        payment_id: int,
        *,
        provider: str,
        authority: str,
        ref_id: str,
        expected_amount_rial: int,
        card_pan: str | None = None,
        card_hash: str | None = None,
        fee_rial: int | None = None,
        status_code: str = "100",
    ) -> tuple[dict[str, Any], bool]:
        """Atomically mark a verified gateway payment ``approved`` and issue ledger credits once.

        Returns ``(payment_row, newly_credited)``.
        Idempotency & safety guarantees:
        * If the order is already ``approved`` with the same ``authority``, returns
          ``(existing_row, False)`` without inserting a second ledger credit.
        * Validates ``payment_channel == 'gateway'``, ``gateway_provider``,
          ``gateway_authority``, ``amount_rial == expected_amount_rial``, and
          positive ``purchased_seconds`` / ``purchased_price`` inside ``BEGIN IMMEDIATE``.
        * Enforces ``idx_ledger_one_credit_per_payment`` and ``idx_payments_gateway_ref``
          at the SQLite level; commits payment status, credit lot, referral bonus,
          and audit entry in one atomic transaction.
        """
        async with self._core._transaction():
            rows = await _rows(
                self._core.db,
                f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ?",
                (int(payment_id),),
            )
            if not rows:
                raise ValueError("payment_not_found")
            order = dict(rows[0])
            if order.get("payment_channel") != "gateway":
                raise ValueError("invalid_payment_channel")
            if str(order.get("gateway_provider") or "") != str(provider):
                raise ValueError("gateway_provider_mismatch")
            if str(order.get("gateway_authority") or "") != str(authority):
                raise ValueError("gateway_authority_mismatch")

            stored_rial = int(order.get("amount_rial") or 0)
            price_toman = int(order.get("purchased_price") or 0)
            seconds = int(order.get("purchased_seconds") or 0)
            user_id = int(order["user_id"])
            plan_code = str(order["plan_code"])
            validity_days = purchase_validity_days(
                plan_code, order.get("purchased_validity_days")
            )

            if (
                stored_rial <= 0
                or price_toman <= 0
                or stored_rial != price_toman * 10
                or stored_rial != int(expected_amount_rial)
                or seconds <= 0
            ):
                raise ValueError("payment_amount_mismatch")

            current_status = str(order["status"])
            if current_status == "approved":
                existing_ref = str(order.get("gateway_ref_id") or "")
                if existing_ref and existing_ref != str(ref_id):
                    raise ValueError("gateway_ref_conflict")
                return order, False

            if current_status not in {"processing", "verification_failed"}:
                raise ValueError(f"invalid_order_status:{current_status}")

            now_dt = self._core._now()
            now_iso = iso(now_dt)
            try:
                cursor = await self._core.db.execute(
                    "UPDATE payments SET "
                    "status = 'approved', "
                    "verified_at = ?, "
                    "reviewed_at = ?, "
                    "gateway_ref_id = ?, "
                    "gateway_card_pan = COALESCE(?, gateway_card_pan), "
                    "gateway_card_hash = COALESCE(?, gateway_card_hash), "
                    "gateway_fee_rial = COALESCE(?, gateway_fee_rial), "
                    "gateway_status_code = ?, "
                    "review_reason = NULL "
                    "WHERE payment_id = ? AND payment_channel = 'gateway' "
                    "AND status IN ('processing', 'verification_failed')",
                    (
                        now_iso,
                        now_iso,
                        str(ref_id),
                        card_pan,
                        card_hash,
                        fee_rial,
                        str(status_code)[:64],
                        int(payment_id),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("duplicate_gateway_reference") from exc

            if cursor.rowcount != 1:
                refreshed = await _rows(
                    self._core.db,
                    f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ?",
                    (int(payment_id),),
                )
                if refreshed and str(refreshed[0]["status"]) == "approved":
                    return dict(refreshed[0]), False
                raise ValueError("payment_transition_rejected")

            expires_credit = (
                iso(now_dt + timedelta(days=int(validity_days)))
                if validity_days
                else None
            )
            await self._core.db.execute(
                "INSERT INTO ledger(user_id, seconds, kind, note, expires_at, created_at, payment_id) "
                "VALUES (?, ?, 'credit', ?, ?, ?, ?)",
                (
                    user_id,
                    seconds,
                    f"plan:{plan_code}",
                    expires_credit,
                    now_iso,
                    int(payment_id),
                ),
            )
            await self._dep_referrals._credit_referral_for_payment(user_id, int(payment_id))
            await self._core.db.execute(
                "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                "VALUES (0, 'gateway_payment_verified', ?, ?, ?)",
                (
                    f"payment:{payment_id} plan:{plan_code} provider:{provider} ref:{ref_id}",
                    user_id,
                    now_iso,
                ),
            )
            final_rows = await _rows(
                self._core.db,
                f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ?",
                (int(payment_id),),
            )
            settled = dict(final_rows[0])

        logger.info(
            "gateway payment settled payment_id=%s user_id=%s provider=%s ref_id=%s seconds=%s",
            payment_id,
            user_id,
            provider,
            ref_id,
            seconds,
        )
        return settled, True

    async def record_gateway_verification_outcome(
        self,
        payment_id: int,
        *,
        new_status: str,
        reason: str,
        status_code: str | None = None,
    ) -> dict[str, Any]:
        """Record a non-paid gateway verification result (``failed``, ``cancelled``, ``verification_failed``).

        Never overwrites a terminal ``approved`` order.
        """
        if new_status not in {"failed", "cancelled", "verification_failed", "expired"}:
            raise ValueError(f"unsupported non-paid gateway status: {new_status}")
        now_iso = iso(self._core._now())
        async with self._core._transaction():
            rows = await _rows(
                self._core.db,
                f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ?",
                (int(payment_id),),
            )
            if not rows:
                raise ValueError("payment_not_found")
            current = dict(rows[0])
            if current.get("payment_channel") != "gateway":
                raise ValueError("invalid_payment_channel")
            if current["status"] in {"approved", "failed", "cancelled", "expired"}:
                return current
            if current["status"] == "verification_failed" and new_status == "cancelled":
                # Once verification reached an ambiguous gateway error, do not let
                # an unverified browser NOK downgrade it to cancelled; only failed/expired/approved.
                return current
            await self._core.db.execute(
                "UPDATE payments SET status = ?, reviewed_at = ?, review_reason = ?, "
                "gateway_status_code = COALESCE(?, gateway_status_code) "
                "WHERE payment_id = ? AND payment_channel = 'gateway' "
                "AND status IN ('pending', 'processing', 'verification_failed')",
                (
                    new_status,
                    now_iso,
                    reason[:300],
                    (status_code or "")[:64] or None,
                    int(payment_id),
                ),
            )
            updated = await _rows(
                self._core.db,
                f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ?",
                (int(payment_id),),
            )
            result = dict(updated[0])
        logger.info(
            "gateway payment outcome payment_id=%s status=%s code=%s",
            payment_id,
            result["status"],
            status_code,
        )
        return result

    # ------------------------------------------------- Manual Card-to-Card Flow
    async def _card_order_replay_tx(
        self, user_id: int, plan_code: str, clean_key: str | None
    ) -> dict[str, Any] | None:
        """An existing order this request replays, or ``None`` to create one.

        Raises :class:`OpenPaymentError` when another open order blocks a new
        one and ``ValueError`` when the idempotency key names another plan.
        """
        if clean_key is not None:
            idem_rows = await _rows(
                self._core.db,
                f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
                "WHERE user_id = ? AND idempotency_key = ?",
                (int(user_id), clean_key),
            )
            if idem_rows:
                existing = dict(idem_rows[0])
                if str(existing["plan_code"]) != str(plan_code) or existing.get("payment_channel") != "manual":
                    raise ValueError("idempotency_key_plan_mismatch")
                return existing
        open_rows = await _rows(
            self._core.db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
            "WHERE user_id = ? AND status IN ('pending','awaiting_payment','pending_review','processing') "
            "ORDER BY payment_id DESC LIMIT 1",
            (int(user_id),),
        )
        if not open_rows:
            return None
        open_order = dict(open_rows[0])
        if (
            open_order.get("payment_channel") == "manual"
            and str(open_order.get("plan_code")) == str(plan_code)
            and open_order.get("status") in {"awaiting_payment", "pending"}
            and not open_order.get("receipt_path")
        ):
            return open_order
        raise OpenPaymentError(str(open_order["plan_code"]))

    async def _check_resubmission_tx(
        self, user_id: int, plan_code: str, resubmission_of: int | None
    ) -> None:
        """A resubmission must follow the owner's own rejected order for the plan."""
        if resubmission_of is None:
            return
        rows = await _rows(
            self._core.db,
            "SELECT user_id, plan_code, status, payment_channel FROM payments "
            "WHERE payment_id = ?",
            (int(resubmission_of),),
        )
        if (
            not rows
            or int(rows[0][0]) != int(user_id)
            or str(rows[0][1]) != str(plan_code)
            or str(rows[0][2]) != "rejected"
            or str(rows[0][3] or "manual") != "manual"
        ):
            raise ValueError("invalid_resubmission")

    async def create_card_order(
        self,
        user_id: int,
        plan_code: str,
        *,
        idempotency_key: str | None = None,
        resubmission_of: int | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Create or replay a web card-to-card order at the server's plan price.

        Returns ``(payment_row, reused)``. The order is a ``manual`` channel row
        in ``awaiting_payment`` with the frozen price snapshot and its exact
        Rial amount, so the receipt review path credits exactly what was shown.
        """
        clean_key = (idempotency_key or "").strip()[:128] or None
        async with self._core._transaction():
            now_dt = self._core._now()
            await self._expire_stale_gateway_orders_tx(now_dt, user_id=user_id)
            replay = await self._card_order_replay_tx(user_id, plan_code, clean_key)
            if replay is not None:
                return replay, True
            await self._check_resubmission_tx(user_id, plan_code, resubmission_of)
            plan_rows = await _rows(
                self._core.db,
                "SELECT hours, price, validity_days, credits FROM plans "
                "WHERE code = ? AND active = 1 AND price > 0",
                (plan_code,),
            )
            if not plan_rows:
                raise ValueError(f"plan {plan_code} is not on sale")
            hours, price_toman, validity_days, plan_credits = plan_rows[0]
            price_int = int(price_toman)
            seconds = plan_row_seconds(plan_credits, hours)
            if seconds <= 0 or price_int <= 0:
                raise ValueError(f"invalid plan pricing for {plan_code}")
            cursor = await self._core.db.execute(
                "INSERT INTO payments(user_id, plan_code, status, created_at, "
                "purchased_seconds, purchased_price, purchased_validity_days, "
                "payment_channel, amount_rial, currency, idempotency_key, resubmission_of) "
                "VALUES (?, ?, 'awaiting_payment', ?, ?, ?, ?, 'manual', ?, 'IRR', ?, ?)",
                (
                    int(user_id),
                    str(plan_code),
                    iso(now_dt),
                    seconds,
                    price_int,
                    validity_days,
                    price_int * 10,
                    clean_key,
                    int(resubmission_of) if resubmission_of is not None else None,
                ),
            )
            payment_id = int(cursor.lastrowid or 0)
            created_rows = await _rows(
                self._core.db,
                f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ?",
                (payment_id,),
            )
            created = dict(created_rows[0])
        logger.info(
            "payment state transition payment_id=%s plan_code=%s status=awaiting_payment channel=card",
            payment_id,
            plan_code,
        )
        return created, False

    async def submit_card_receipt(
        self,
        payment_id: int,
        user_id: int,
        *,
        receipt_path: str,
        receipt_hash: str,
        reference: str | None = None,
        card_last4: str | None = None,
        paid_at: str | None = None,
    ) -> dict[str, Any]:
        """Attach a stored receipt and move the owner's order into review.

        The duplicate-receipt check, the state transition and its audit row
        commit together. Raises ``ValueError('duplicate_receipt')`` when the
        same image backs another live order and ``ValueError('invalid_state')``
        when the order is not the owner's unsubmitted manual order.
        """
        async with self._core._transaction():
            duplicate = await _rows(
                self._core.db,
                "SELECT payment_id FROM payments WHERE receipt_hash = ? AND payment_id != ? "
                "AND status != 'cancelled' LIMIT 1",
                (receipt_hash, int(payment_id)),
            )
            if duplicate:
                raise ValueError("duplicate_receipt")
            now = iso(self._core._now())
            cursor = await self._core.db.execute(
                "UPDATE payments SET receipt_path = ?, receipt_hash = ?, status = 'pending_review', "
                "receipt_reference = ?, receipt_card_last4 = ?, receipt_paid_at = ?, "
                "receipt_submitted_at = ? "
                "WHERE payment_id = ? AND user_id = ? AND payment_channel = 'manual' "
                "AND status IN ('pending','awaiting_payment') AND receipt_path IS NULL",
                (
                    receipt_path,
                    receipt_hash,
                    reference,
                    card_last4,
                    paid_at,
                    now,
                    int(payment_id),
                    int(user_id),
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError("invalid_state")
            await self._core.db.execute(
                "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                "VALUES (0, 'payment_receipt_submitted', ?, ?, ?)",
                (f"payment:{int(payment_id)}", int(user_id), now),
            )
            rows = await _rows(
                self._core.db,
                f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ?",
                (int(payment_id),),
            )
            submitted = dict(rows[0])
        logger.info(
            "payment receipt stored payment_id=%s status=pending_review channel=card",
            payment_id,
        )
        return submitted

    async def cancel_payment(self, payment_id: int, user_id: int) -> bool:
        async with self._core._transaction():
            cursor = await self._core.db.execute(
                "UPDATE payments SET status = 'cancelled', reviewed_at = ?, reviewed_by = ?, "
                "review_reason = 'cancelled by owner before receipt' "
                "WHERE payment_id = ? AND user_id = ? AND payment_channel = 'manual' "
                "AND status IN ('pending','awaiting_payment') "
                "AND receipt_path IS NULL",
                (iso(self._core._now()), user_id, payment_id, user_id),
            )
            changed = bool(cursor.rowcount)
        if changed:
            logger.info(
                "payment state transition payment_id=%s status=cancelled",
                payment_id,
            )
        return changed

    async def set_payment_receipt(
        self, payment_id: int, receipt_path: str, user_id: int | None = None,
        *, receipt_hash: str | None = None,
    ) -> bool:
        async with self._core._transaction():
            if receipt_hash is not None:
                dup_rows = await _rows(
                    self._core.db,
                    "SELECT payment_id FROM payments WHERE receipt_hash = ? AND payment_id != ? "
                    "AND status != 'cancelled' LIMIT 1",
                    (receipt_hash, int(payment_id)),
                )
                if dup_rows:
                    return False
            ownership = "AND user_id = ? " if user_id is not None else ""
            params: tuple[Any, ...] = (receipt_path, receipt_hash, payment_id)
            if user_id is not None:
                params += (int(user_id),)
            cursor = await self._core.db.execute(
                "UPDATE payments SET receipt_path = ?, receipt_hash = ?, status = 'pending_review' "
                f"WHERE payment_id = ? {ownership}"
                "AND payment_channel = 'manual' "
                "AND status IN ('pending','awaiting_payment') "
                "AND receipt_path IS NULL",
                params,
            )
            changed = bool(cursor.rowcount)
        if changed:
            logger.info(
                "payment receipt stored payment_id=%s status=pending_review",
                payment_id,
            )
        return changed

    async def other_payment_with_receipt_hash(self, payment_id: int, receipt_hash: str) -> int | None:
        rows = await _rows(
            self._core.read_db,
            "SELECT payment_id FROM payments WHERE receipt_hash = ? AND payment_id != ? "
            "AND status != 'cancelled' ORDER BY payment_id LIMIT 1",
            (receipt_hash, int(payment_id)),
        )
        return int(rows[0][0]) if rows else None

    async def forget_receipts(self, paths: tuple[str, ...] | list[str]) -> int:
        cleaned = tuple(dict.fromkeys(path for path in paths if path))
        if not cleaned:
            return 0
        now = iso(self._core._now())
        async with self._core._transaction():
            cleared = 0
            for path in cleaned:
                cursor = await self._core.db.execute(
                    "UPDATE payments SET receipt_path = NULL WHERE receipt_path = ?",
                    (path,),
                )
                matched = max(0, int(cursor.rowcount or 0))
                cleared += matched
                if matched:
                    await self._core.db.execute(
                        "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                        "VALUES (0, 'receipt_expired', ?, NULL, ?)",
                        (path, now),
                    )
            return cleared

    async def payment(self, payment_id: int) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ?",
            (payment_id,),
        )
        return dict(rows[0]) if rows else None

    async def user_payment(self, user_id: int, payment_id: int) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments WHERE payment_id = ? AND user_id = ?",
            (int(payment_id), int(user_id)),
        )
        return dict(rows[0]) if rows else None

    async def open_awaiting_payment_for_user(
        self, user_id: int
    ) -> dict[str, Any] | None:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
            "WHERE user_id = ? AND payment_channel = 'manual' "
            "AND status IN ('awaiting_payment', 'pending') "
            "AND receipt_path IS NULL ORDER BY payment_id DESC LIMIT 1",
            (user_id,),
        )
        return dict(rows[0]) if rows else None

    async def open_payment_for_user(self, user_id: int) -> dict[str, Any] | None:
        """Find an open manual order regardless of newer terminal history."""
        rows = await _rows(
            self._core.read_db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
            "WHERE user_id = ? AND payment_channel = 'manual' "
            "AND status IN ('awaiting_payment', 'pending', 'pending_review') "
            "ORDER BY payment_id DESC LIMIT 1",
            (int(user_id),),
        )
        return dict(rows[0]) if rows else None

    async def open_any_payment_for_user(self, user_id: int) -> dict[str, Any] | None:
        """Find any open manual or gateway order for ``user_id``."""
        rows = await _rows(
            self._core.read_db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
            "WHERE user_id = ? AND status IN ('awaiting_payment', 'pending', 'pending_review', 'processing') "
            "ORDER BY payment_id DESC LIMIT 1",
            (int(user_id),),
        )
        return dict(rows[0]) if rows else None

    async def count_user_payments(self, user_id: int) -> int:
        rows = await _rows(self._core.read_db, "SELECT COUNT(*) FROM payments WHERE user_id = ?", (int(user_id),))
        return int(rows[0][0])

    async def pending_payments(self) -> list[dict[str, Any]]:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
            "WHERE payment_channel = 'manual' "
            "AND status IN ('pending','awaiting_payment','pending_review') "
            "ORDER BY payment_id",
        )
        return [dict(row) for row in rows]

    async def awaiting_payments(self) -> list[dict[str, Any]]:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
            "WHERE payment_channel = 'manual' AND status = 'awaiting_payment' "
            "ORDER BY payment_id",
        )
        return [dict(row) for row in rows]

    async def pending_review_payments(
        self, *, limit: int | None = None, offset: int = 0
    ) -> list[dict[str, Any]]:
        query = (
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
            "WHERE payment_channel = 'manual' "
            "AND status IN ('pending_review','pending') AND receipt_path IS NOT NULL "
            "ORDER BY payment_id"
        )
        params: tuple[Any, ...] = ()
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            params = (max(0, int(limit)), max(0, int(offset)))
        rows = await _rows(self._core.read_db, query, params)
        return [dict(row) for row in rows]

    async def count_pending_review_payments(self) -> int:
        rows = await _rows(
            self._core.read_db,
            "SELECT COUNT(*) FROM payments "
            "WHERE payment_channel = 'manual' "
            "AND status IN ('pending_review','pending') AND receipt_path IS NOT NULL",
        )
        return int(rows[0][0]) if rows else 0

    async def all_payments(
        self, limit: int = 50, offset: int = 0, status: str | None = None
    ) -> list[dict[str, Any]]:
        capped_limit = max(1, min(500, int(limit)))
        safe_offset = max(0, int(offset))
        where = ""
        params: tuple[Any, ...] = (capped_limit, safe_offset)
        if status:
            where = "WHERE status = ? "
            params = (str(status), capped_limit, safe_offset)
        rows = await _rows(
            self._core.read_db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments {where}"
            "ORDER BY payment_id DESC LIMIT ? OFFSET ?",
            params,
        )
        return [dict(row) for row in rows]

    async def payment_history_paginated(
        self, user_id: int, limit: int = 10, offset: int = 0
    ) -> list[dict[str, Any]]:
        rows = await _rows(
            self._core.read_db,
            f"SELECT {self._PAYMENT_COLUMNS} FROM payments "
            "WHERE user_id = ? ORDER BY payment_id DESC LIMIT ? OFFSET ?",
            (user_id, limit, offset),
        )
        return [dict(row) for row in rows]

    async def review_payment(
        self,
        payment_id: int,
        approved: bool,
        admin_id: int,
        *,
        reason: str = "",
    ) -> bool:
        if not approved and not reason.strip():
            raise ValueError("rejecting a payment requires a reason")
        async with self._core._transaction():
            rows = await _rows(
                self._core.db,
                "SELECT status, user_id, plan_code, purchased_seconds, "
                "purchased_validity_days, receipt_path, purchased_price, payment_channel "
                "FROM payments WHERE payment_id = ?",
                (payment_id,),
            )
            if not rows:
                return False
            status = str(rows[0][0])
            receipt_path = rows[0][5]
            channel = str(rows[0][7] or "manual")
            if channel != "manual" or status not in ("pending_review", "pending") or not receipt_path:
                return False
            user_id, plan_code = int(rows[0][1]), str(rows[0][2])
            seconds = int(rows[0][3] or 0)
            price = int(rows[0][6] or 0)
            validity_days = purchase_validity_days(plan_code, rows[0][4])
            if approved and (seconds <= 0 or price <= 0):
                raise PaymentSnapshotError(payment_id)
            now_dt = self._core._now()
            now = iso(now_dt)
            cursor = await self._core.db.execute(
                "UPDATE payments SET status = ?, reviewed_at = ?, reviewed_by = ?, "
                "review_reason = ? WHERE payment_id = ? AND payment_channel = 'manual' "
                "AND status IN ('pending_review','pending') AND receipt_path IS NOT NULL",
                (
                    "approved" if approved else "rejected",
                    now,
                    admin_id,
                    reason.strip()[:400] or None,
                    payment_id,
                ),
            )
            if cursor.rowcount != 1:
                return False
            if approved:
                expires = (
                    iso(now_dt + timedelta(days=int(validity_days)))
                    if validity_days
                    else None
                )
                await self._core.db.execute(
                    "INSERT INTO ledger(user_id, seconds, kind, note, expires_at, created_at, "
                    "payment_id) VALUES (?, ?, 'credit', ?, ?, ?, ?)",
                    (user_id, seconds, f"plan:{plan_code}", expires, now, payment_id),
                )
                # The referrer's reward commits with the approval itself, so a
                # rollback can never pay it without the buyer's credit.
                await self._dep_referrals._credit_referral_for_payment(user_id, payment_id)
            await self._core.db.execute(
                "INSERT INTO audit(admin_id, action, detail, subject_user, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    admin_id,
                    "payment_approved" if approved else "payment_rejected",
                    f"payment:{payment_id} plan:{plan_code}"
                    + (f" reason:{reason.strip()[:200]}" if reason.strip() else ""),
                    user_id,
                    now,
                ),
            )
        logger.info(
            "payment reviewed payment_id=%s decision=%s",
            payment_id,
            "approved" if approved else "rejected",
        )
        return True

    async def payment_history(
        self, user_id: int, limit: int = 10
    ) -> list[dict[str, Any]]:
        rows = await _rows(
            self._core.read_db,
            "SELECT payment_id, plan_code, status, receipt_path, created_at, "
            "reviewed_at FROM payments "
            "WHERE user_id = ? ORDER BY payment_id DESC LIMIT ?",
            (user_id, limit),
        )
        return [dict(row) for row in rows]


#: Backwards-compatible alias for the pre-Phase-5 mixin name.
PaymentsRepositoryMixin = PaymentsRepository
