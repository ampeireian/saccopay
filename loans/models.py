"""Loans with Chairperson approval workflow; immutable repayments."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Loan(models.Model):
    class Status(models.TextChoices):
        PENDING_APPROVAL = "PENDING_APPROVAL", "Pending approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        ACTIVE = "ACTIVE", "Active"
        PAID = "PAID", "Paid"
        DEFAULTED = "DEFAULTED", "Defaulted"
        WRITTEN_OFF = "WRITTEN_OFF", "Written off"

    sacco = models.ForeignKey("saccos.SACCO", on_delete=models.CASCADE, related_name="loans")
    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="loans",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="loans_created",
    )

    loan_number = models.CharField(max_length=32)
    principal = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    interest_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("10.00"),
        help_text="Percentage, e.g. 10.00 = 10%.",
    )
    total_payable = models.DecimalField(max_digits=14, decimal_places=2)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_APPROVAL)

    disbursed_on = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True, db_index=True)

    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="loans_approved",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    last_reminder_sent_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(fields=("sacco", "loan_number"), name="uniq_loan_number_per_sacco"),
            models.CheckConstraint(
                condition=models.Q(principal__gt=0),
                name="loan_principal_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(interest_rate__gte=0),
                name="loan_interest_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(total_payable__gte=models.F("principal")),
                name="loan_total_ge_principal",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status__in=["REJECTED", "PENDING_APPROVAL"])
                    | models.Q(disbursed_on__isnull=False, due_date__isnull=False)
                ),
                name="loan_approved_has_dates",
            ),
        ]
        indexes = [
            models.Index(fields=("sacco", "status"), name="idx_loan_sacco_status"),
            models.Index(fields=("sacco", "member", "status"), name="idx_loan_sacco_member_status"),
            models.Index(fields=("sacco", "due_date"), name="idx_loan_sacco_due"),
        ]

    def __str__(self) -> str:
        return f"{self.loan_number} · {self.member_id} · {self.status}"

    # ---------- Money properties ----------
    @property
    def amount_repaid(self) -> Decimal:
        agg = self.repayments.filter(is_reversal=False).aggregate(
            total=models.Sum("amount")
        )["total"] or Decimal("0.00")
        reversals = self.repayments.filter(is_reversal=True).aggregate(
            total=models.Sum("amount")
        )["total"] or Decimal("0.00")
        return (agg - reversals).quantize(Decimal("0.01"))

    @property
    def outstanding_balance(self) -> Decimal:
        return (self.total_payable - self.amount_repaid).quantize(Decimal("0.01"))

    @property
    def is_overdue(self) -> bool:
        return (
            self.status == self.Status.ACTIVE
            and self.due_date is not None
            and timezone.localdate() > self.due_date
            and self.outstanding_balance > 0
        )

    @property
    def days_overdue(self) -> int:
        if not self.is_overdue:
            return 0
        return (timezone.localdate() - self.due_date).days

    @property
    def repayment_progress_pct(self) -> int:
        if self.total_payable == 0:
            return 0
        pct = int((self.amount_repaid / self.total_payable) * 100)
        return max(0, min(100, pct))

    # ---------- Schedule ----------
    def build_schedule(self, installments: int = 1) -> list[dict]:
        """
        Simple equal-installment schedule from disbursed_on to due_date.
        Used for member display only; not persisted.
        """
        if not self.disbursed_on or not self.due_date:
            return []
        total_days = max(1, (self.due_date - self.disbursed_on).days)
        step = max(1, total_days // installments)
        per = (self.total_payable / installments).quantize(Decimal("0.01"))
        rows: list[dict] = []
        running = Decimal("0.00")
        for i in range(1, installments + 1):
            when = self.disbursed_on + timedelta(days=step * i)
            if i == installments:
                # Adjust last installment so it sums exactly.
                amt = (self.total_payable - running).quantize(Decimal("0.01"))
            else:
                amt = per
            running += amt
            rows.append({"n": i, "due_on": when, "amount": amt})
        return rows

    # ---------- Deletion guard ----------
    def delete(self, *args, **kwargs):
        if self.status in (self.Status.ACTIVE, self.Status.PAID, self.Status.DEFAULTED):
            raise RuntimeError("Active/paid loans cannot be deleted.")
        super().delete(*args, **kwargs)


# ---------------------------------------------------------------------------
# Repayments
# ---------------------------------------------------------------------------
class LoanRepayment(models.Model):
    """
    IMMUTABLE repayment row. Corrections are reversal rows (is_reversal=True),
    never edits.
    """

    class Method(models.TextChoices):
        CASH = "CASH", "Cash"
        MTN_MOMO = "MTN_MOMO", "MTN Mobile Money"
        AIRTEL_MONEY = "AIRTEL_MONEY", "Airtel Money"
        BANK = "BANK", "Bank transfer"

    sacco = models.ForeignKey("saccos.SACCO", on_delete=models.CASCADE, related_name="loan_repayments")
    loan = models.ForeignKey(Loan, on_delete=models.PROTECT, related_name="repayments")
    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="loan_repayments",
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="loan_repayments_recorded",
    )

    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    method = models.CharField(max_length=16, choices=Method.choices, default=Method.CASH)
    reference = models.CharField(max_length=80, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    paid_on = models.DateField(default=timezone.localdate, db_index=True)

    reversal_of = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reversed_by",
    )
    is_reversal = models.BooleanField(default=False)

    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ("-paid_on", "-created_at")
        indexes = [
            models.Index(fields=("sacco", "loan", "-paid_on"), name="idx_repay_sacco_loan_date"),
            models.Index(fields=("sacco", "member"), name="idx_repay_sacco_member"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="repay_amount_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(is_reversal=True, reversal_of__isnull=False)
                    | models.Q(is_reversal=False, reversal_of__isnull=True)
                ),
                name="repay_reversal_flag_consistent",
            ),
        ]

    def __str__(self) -> str:
        return f"Repay {self.amount} · loan {self.loan_id} · {self.paid_on}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise RuntimeError("LoanRepayment is immutable. Post a reversal row instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("LoanRepayment is immutable. Post a reversal row instead.")