"""Loan lifecycle services."""
from __future__ import annotations

import secrets
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from loans.models import Loan, LoanRepayment
from saccos.models import SACCO
from saccos.services.audit import log_action


class LoanError(Exception):
    """Business-level loan error."""


def generate_loan_number(sacco: SACCO) -> str:
    n = Loan.objects.filter(sacco=sacco).count() + 1
    return f"LN-{n:05d}"


def _clean_amount(raw, field: str = "amount") -> Decimal:
    try:
        amt = Decimal(str(raw)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise LoanError(f"Enter a valid {field}.") from exc
    if amt <= 0:
        raise LoanError(f"{field.capitalize()} must be greater than zero.")
    return amt


@transaction.atomic
def create_loan(
    *,
    sacco: SACCO,
    member,
    principal,
    interest_rate=Decimal("10.00"),
    due_date: date | None = None,
    created_by,
    request=None,
) -> Loan:
    """
    Create a pending loan. No money moves. Chairperson must approve.
    """
    if member.sacco_id != sacco.id:
        raise LoanError("Member does not belong to this SACCO.")
    if member.role != "MEMBER":
        raise LoanError("Loans can only be issued to members.")

    principal_amt = _clean_amount(principal, "principal")
    try:
        rate = Decimal(str(interest_rate)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise LoanError("Enter a valid interest rate.") from exc
    if rate < 0:
        raise LoanError("Interest rate cannot be negative.")

    total = (principal_amt * (Decimal("1") + rate / Decimal("100"))).quantize(Decimal("0.01"))

    if due_date is None:
        due_date = timezone.localdate() + timedelta(days=30)
    if due_date <= timezone.localdate():
        raise LoanError("Due date must be in the future.")

    loan = Loan.objects.create(
        sacco=sacco,
        member=member,
        created_by=created_by,
        loan_number=generate_loan_number(sacco),
        principal=principal_amt,
        interest_rate=rate,
        total_payable=total,
        status=Loan.Status.PENDING_APPROVAL,
        due_date=due_date,
    )

    log_action(
        sacco=sacco,
        actor=created_by,
        action="LOAN_CREATED",
        target_repr=f"{loan.loan_number} · {member.full_name}",
        amount=principal_amt,
        notes=f"Total payable UGX {total:,.2f}, due {due_date.isoformat()}",
        ip_address=_ip(request),
    )
    return loan


@transaction.atomic
def approve_loan(*, loan: Loan, approver, request=None) -> Loan:
    """
    Chairperson approves → status ACTIVE, disburse today.
    Idempotent failure: raises if not pending.
    """
    if loan.status != Loan.Status.PENDING_APPROVAL:
        raise LoanError(f"Cannot approve a loan in status {loan.status}.")

    today = timezone.localdate()
    if loan.due_date and loan.due_date <= today:
        raise LoanError("Due date has already passed; edit the loan first.")

    loan.status = Loan.Status.ACTIVE
    loan.disbursed_on = today
    loan.approved_by = approver
    loan.approved_at = timezone.now()
    loan.rejection_reason = ""
    loan.save(update_fields=["status", "disbursed_on", "approved_by", "approved_at", "rejection_reason", "updated_at"])

    log_action(
        sacco=loan.sacco,
        actor=approver,
        action="LOAN_APPROVED",
        target_repr=f"{loan.loan_number} · {loan.member.full_name}",
        amount=loan.principal,
        notes=f"Approved and disbursed on {today.isoformat()}",
        ip_address=_ip(request),
    )
    return loan


@transaction.atomic
def reject_loan(*, loan: Loan, rejector, reason: str, request=None) -> Loan:
    if loan.status != Loan.Status.PENDING_APPROVAL:
        raise LoanError(f"Cannot reject a loan in status {loan.status}.")
    if not reason or not reason.strip():
        raise LoanError("A rejection reason is required.")

    loan.status = Loan.Status.REJECTED
    loan.rejection_reason = reason.strip()[:2000]
    loan.approved_by = rejector
    loan.approved_at = timezone.now()
    loan.save(update_fields=["status", "rejection_reason", "approved_by", "approved_at", "updated_at"])

    log_action(
        sacco=loan.sacco,
        actor=rejector,
        action="LOAN_REJECTED",
        target_repr=f"{loan.loan_number} · {loan.member.full_name}",
        amount=loan.principal,
        notes=reason.strip()[:2000],
        ip_address=_ip(request),
    )
    return loan


@transaction.atomic
def record_repayment(
    *,
    loan: Loan,
    amount,
    method: str = LoanRepayment.Method.CASH,
    reference: str = "",
    notes: str = "",
    paid_on: date | None = None,
    recorded_by,
    request=None,
) -> LoanRepayment:
    if loan.status not in (Loan.Status.ACTIVE, Loan.Status.DEFAULTED):
        raise LoanError("Only active/defaulted loans accept repayments.")

    amt = _clean_amount(amount)
    outstanding = loan.outstanding_balance
    if amt > outstanding:
        raise LoanError(
            f"Repayment exceeds outstanding balance (UGX {outstanding:,.2f})."
        )

    repayment = LoanRepayment.objects.create(
        sacco=loan.sacco,
        loan=loan,
        member=loan.member,
        recorded_by=recorded_by,
        amount=amt,
        method=method,
        reference=reference.strip(),
        notes=notes.strip(),
        paid_on=paid_on or timezone.localdate(),
    )

    # If fully paid, transition the loan.
    loan.refresh_from_db()
    if loan.outstanding_balance <= Decimal("0.00"):
        loan.status = Loan.Status.PAID
        loan.save(update_fields=["status", "updated_at"])

    log_action(
        sacco=loan.sacco,
        actor=recorded_by,
        action="LOAN_REPAYMENT",
        target_repr=f"{loan.loan_number} · {loan.member.full_name}",
        amount=amt,
        notes=f"ref={repayment.reference}" if repayment.reference else "",
        ip_address=_ip(request),
    )
    return repayment


@transaction.atomic
def reverse_repayment(*, repayment: LoanRepayment, actor, reason: str = "", request=None) -> LoanRepayment:
    if repayment.is_reversal:
        raise LoanError("A reversal cannot itself be reversed.")
    if repayment.reversed_by.exists():
        raise LoanError("This repayment has already been reversed.")
    if repayment.loan.status == Loan.Status.PAID and repayment.loan.outstanding_balance <= Decimal("0.00"):
        # After reversal, loan will no longer be fully paid; fix status after insert.
        pass

    reversal = LoanRepayment.objects.create(
        sacco=repayment.sacco,
        loan=repayment.loan,
        member=repayment.member,
        recorded_by=actor,
        amount=repayment.amount,
        method=repayment.method,
        reference=f"REV-{repayment.id}",
        notes=(reason or f"Reversal of repayment {repayment.id}")[:255],
        paid_on=timezone.localdate(),
        reversal_of=repayment,
        is_reversal=True,
    )

    loan = repayment.loan
    loan.refresh_from_db()
    if loan.status == Loan.Status.PAID and loan.outstanding_balance > 0:
        loan.status = Loan.Status.ACTIVE
        loan.save(update_fields=["status", "updated_at"])

    log_action(
        sacco=repayment.sacco,
        actor=actor,
        action="LOAN_REPAYMENT_REVERSED",
        target_repr=f"Repayment {repayment.id} · loan {loan.loan_number}",
        amount=repayment.amount,
        notes=reason or "",
        ip_address=_ip(request),
    )
    return reversal


def _ip(request):
    if request is None:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    return xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR")