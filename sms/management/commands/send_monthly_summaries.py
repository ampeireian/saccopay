"""Send monthly savings summaries. Run on the 1st of each month."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db.models import Sum
from django.utils import timezone

from accounts.models import Role
from ledger.models import Transaction, member_savings_balance
from loans.models import Loan
from saccos.models import SACCO
from sms.services import sms_monthly_summary


class Command(BaseCommand):
    help = "Send each member a monthly savings summary SMS."

    def handle(self, *args, **opts):
        today = timezone.localdate()
        # Summarize the previous month.
        first_of_this_month = today.replace(day=1)
        last_month_end = first_of_this_month - timedelta(days=1)
        month_start = last_month_end.replace(day=1)
        month_label = month_start.strftime("%B %Y")

        total_sent = 0
        total_skipped = 0

        for sacco in SACCO.objects.filter(is_active=True):
            members = sacco.users.filter(role=Role.MEMBER)
            for member in members:
                try:
                    # Opening balance = sum of effective rows before month_start.
                    opening = self._balance_before(sacco, member, month_start)
                    deposits = self._deposits_between(sacco, member, month_start, last_month_end)
                    closing = opening + deposits  # simplification; actual balance recomputed below
                    closing = member_savings_balance(member)

                    loan_out = (
                        Loan.objects
                        .filter(sacco=sacco, member=member, status=Loan.Status.ACTIVE)
                        .aggregate(t=Sum("total_payable"))["t"]
                        or Decimal("0")
                    )

                    log = sms_monthly_summary(
                        sacco=sacco,
                        member=member,
                        month_label=month_label,
                        opening=opening,
                        deposits=deposits,
                        closing=closing,
                        loan_outstanding=loan_out,
                    )
                    if log and log.status == log.Status.SENT:
                        total_sent += 1
                    else:
                        total_skipped += 1
                except Exception as exc:
                    total_skipped += 1
                    self.stdout.write(self.style.WARNING(
                        f"Member {member.id} ({member.phone_number}): {exc}"
                    ))

        self.stdout.write(self.style.SUCCESS(
            f"Monthly summaries for {month_label} — "
            f"sent: {total_sent}, skipped/failed: {total_skipped}"
        ))

    def _balance_before(self, sacco, member, before: date) -> Decimal:
        rows = Transaction.objects.filter(
            sacco=sacco, member=member, occurred_on__lt=before,
        )
        dep = rows.filter(
            type__in=[Transaction.Type.SAVINGS_DEPOSIT, Transaction.Type.SHARE_PURCHASE],
            is_reversal=False,
        ).aggregate(t=Sum("amount"))["t"] or Decimal("0")
        wd = rows.filter(
            type=Transaction.Type.WITHDRAWAL, is_reversal=False,
        ).aggregate(t=Sum("amount"))["t"] or Decimal("0")
        rev = rows.filter(is_reversal=True).aggregate(t=Sum("amount"))["t"] or Decimal("0")
        return (dep - wd - rev).quantize(Decimal("0.01"))

    def _deposits_between(self, sacco, member, start: date, end: date) -> Decimal:
        dep = (
            Transaction.objects
            .filter(
                sacco=sacco, member=member,
                type__in=[Transaction.Type.SAVINGS_DEPOSIT, Transaction.Type.SHARE_PURCHASE],
                is_reversal=False,
                occurred_on__gte=start, occurred_on__lte=end,
            )
            .aggregate(t=Sum("amount"))["t"] or Decimal("0")
        )
        wd = (
            Transaction.objects
            .filter(
                sacco=sacco, member=member,
                type=Transaction.Type.WITHDRAWAL, is_reversal=False,
                occurred_on__gte=start, occurred_on__lte=end,
            )
            .aggregate(t=Sum("amount"))["t"] or Decimal("0")
        )
        return (dep - wd).quantize(Decimal("0.01"))