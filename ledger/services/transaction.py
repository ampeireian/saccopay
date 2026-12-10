"""Immutable savings ledger writer + reversal."""
from __future__ import annotations

import secrets
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from ledger.models import Transaction, member_savings_balance
from saccos.models import SACCO
from saccos.services.audit import log_action


class LedgerError(Exception):
    """Business-level error (insufficient funds, wrong reversal target, etc.)."""


def generate_transaction_reference(prefix: str = "TXN") -> str:
    return f"{prefix}-{timezone.now():%Y%m%d%H%M%S}-{secrets.token_hex(3).upper()}"


def _clean_amount(raw) -> Decimal:
    try:
        amt = Decimal(str(raw)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise LedgerError("Enter a valid amount.") from exc
    if amt <= 0:
        raise LedgerError("Amount must be greater than zero.")
    return amt


@transaction.atomic
def post_transaction(
    *,
    sacco: SACCO,
    member,
    type_: str,
    amount,
    method: str = Transaction.Method.CASH,
    reference: str = "",
    notes: str = "",
    occurred_on: date | None = None,
    recorded_by=None,
    request=None,
) -> Transaction:
    """
    Insert one immutable ledger row. For WITHDRAWAL, checks sufficient balance.
    Returns the created row.
    """
    if member.sacco_id != sacco.id:
        raise LedgerError("Member does not belong to this SACCO.")

    amt = _clean_amount(amount)
    occurred_on = occurred_on or timezone.localdate()

    if type_ not in (
        Transaction.Type.SAVINGS_DEPOSIT,
        Transaction.Type.SHARE_PURCHASE,
        Transaction.Type.WITHDRAWAL,
    ):
        raise LedgerError(f"post_transaction cannot create type {type_!r}; use reverse_transaction instead.")

    if type_ == Transaction.Type.WITHDRAWAL:
        balance = member_savings_balance(member)
        if amt > balance:
            raise LedgerError(
                f"Insufficient balance. Available: UGX {balance:,.2f}."
            )

    txn = Transaction.objects.create(
        sacco=sacco,
        member=member,
        recorded_by=recorded_by,
        type=type_,
        amount=amt,
        method=method,
        reference=reference.strip() or generate_transaction_reference(),
        notes=notes.strip(),
        occurred_on=occurred_on,
    )

    log_action(
        sacco=sacco,
        actor=recorded_by,
        action={
            Transaction.Type.SAVINGS_DEPOSIT: "DEPOSIT",
            Transaction.Type.WITHDRAWAL: "WITHDRAWAL",
            Transaction.Type.SHARE_PURCHASE: "SHARE_PURCHASE",
        }[type_],
        target_repr=f"{member.full_name} ({member.phone_number})",
        amount=amt,
        notes=f"ref={txn.reference}",
        ip_address=_ip(request),
    )
    return txn


@transaction.atomic
def reverse_transaction(
    *,
    original: Transaction,
    actor,
    reason: str = "",
    request=None,
) -> Transaction:
    """
    Reverse an existing transaction by inserting a REVERSAL row pointing back.
    The original row is never edited.
    """
    if original.is_reversal:
        raise LedgerError("Reversals cannot themselves be reversed.")
    if original.reversed_by.exists():
        raise LedgerError("This transaction has already been reversed.")

    reversal = Transaction.objects.create(
        sacco=original.sacco,
        member=original.member,
        recorded_by=actor,
        type=Transaction.Type.REVERSAL,
        amount=original.amount,
        method=original.method,
        reference=generate_transaction_reference("REV"),
        notes=(reason or f"Reversal of {original.reference}")[:255],
        occurred_on=timezone.localdate(),
        reversal_of=original,
        is_reversal=True,
    )

    log_action(
        sacco=original.sacco,
        actor=actor,
        action="REVERSAL",
        target_repr=f"Txn {original.id} · {original.member.full_name}",
        amount=original.amount,
        notes=reason or f"Reversed {original.reference}",
        ip_address=_ip(request),
    )
    return reversal


def _ip(request):
    if request is None:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    return xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR")