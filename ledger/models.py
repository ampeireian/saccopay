"""Immutable savings ledger."""
from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Sum
from django.utils import timezone


class Transaction(models.Model):
    """
    IMMUTABLE savings ledger row.

    - Savings balance = sum of effective amounts for a member.
    - Effective amount = +amount for SAVINGS_DEPOSIT / SHARE_PURCHASE,
                        -amount for WITHDRAWAL,
                        0 for REVERSAL (offset rows; the reversed row itself
                        is neutralized by setting its own reversal to True).
    - A reversal NEVER edits the original row. Instead:
        1. A new REVERSAL row is inserted with reversal_of=<original>.
        2. The original row is left as-is; the reversal row's amount has the
           opposite sign (post_transaction enforces that).
    """

    class Type(models.TextChoices):
        SAVINGS_DEPOSIT = "SAVINGS_DEPOSIT", "Savings deposit"
        WITHDRAWAL = "WITHDRAWAL", "Withdrawal"
        SHARE_PURCHASE = "SHARE_PURCHASE", "Share purchase"
        REVERSAL = "REVERSAL", "Reversal"

    class Method(models.TextChoices):
        CASH = "CASH", "Cash"
        MTN_MOMO = "MTN_MOMO", "MTN Mobile Money"
        AIRTEL_MONEY = "AIRTEL_MONEY", "Airtel Money"
        BANK = "BANK", "Bank transfer"

    sacco = models.ForeignKey("saccos.SACCO", on_delete=models.CASCADE, related_name="transactions")
    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="transactions",
        help_text="The member whose savings book this row belongs to.",
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="transactions_recorded",
    )

    type = models.CharField(max_length=24, choices=Type.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    method = models.CharField(max_length=16, choices=Method.choices, default=Method.CASH)
    reference = models.CharField(max_length=80, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    occurred_on = models.DateField(default=timezone.localdate, db_index=True)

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
        ordering = ("-occurred_on", "-created_at")
        indexes = [
            models.Index(fields=("sacco", "member", "-occurred_on"), name="idx_txn_sacco_member_date"),
            models.Index(fields=("sacco", "type"), name="idx_txn_sacco_type"),
            models.Index(fields=("sacco", "-created_at"), name="idx_txn_sacco_time"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="txn_amount_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(is_reversal=True, reversal_of__isnull=False)
                    | models.Q(is_reversal=False, reversal_of__isnull=True)
                ),
                name="txn_reversal_flag_consistent",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.type} {self.amount} for {self.member_id} on {self.occurred_on}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise RuntimeError("Transaction is immutable. Post a reversal row instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("Transaction is immutable. Post a reversal row instead.")

    @property
    def signed_amount(self) -> Decimal:
        if self.type == self.Type.REVERSAL:
            return Decimal("0")
        if self.type == self.Type.WITHDRAWAL:
            return -self.amount
        return self.amount


# ---------------------------------------------------------------------------
# Balance helper
# ---------------------------------------------------------------------------
def member_savings_balance(member) -> Decimal:
    """
    Effective balance for a member, tenant-scoped.
    Withdrawals and reversals-of-deposits subtract; reversals-of-withdrawals add.
    """
    if member is None or getattr(member, "sacco_id", None) is None:
        return Decimal("0.00")

    deposits = (
        Transaction.objects.filter(sacco_id=member.sacco_id, member=member)
        .exclude(type=Transaction.Type.REVERSAL)
        .filter(type__in=[Transaction.Type.SAVINGS_DEPOSIT, Transaction.Type.SHARE_PURCHASE])
        .aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    withdrawals = (
        Transaction.objects.filter(sacco_id=member.sacco_id, member=member)
        .filter(type=Transaction.Type.WITHDRAWAL)
        .aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    reversals = Transaction.objects.filter(
        sacco_id=member.sacco_id,
        member=member,
        is_reversal=True,
    ).select_related("reversal_of")

    # A reversal offsets whatever it reversed.
    reversal_offset = Decimal("0.00")
    for rev in reversals:
        original = rev.reversal_of
        if original is None:
            continue
        if original.type in (Transaction.Type.SAVINGS_DEPOSIT, Transaction.Type.SHARE_PURCHASE):
            reversal_offset -= rev.amount
        elif original.type == Transaction.Type.WITHDRAWAL:
            reversal_offset += rev.amount

    return (deposits - withdrawals + reversal_offset).quantize(Decimal("0.01"))