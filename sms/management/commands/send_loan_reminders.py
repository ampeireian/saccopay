"""Send loan due / overdue reminders. Run daily."""
from __future__ import annotations

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from loans.models import Loan
from sms.services import sms_loan_due_1_day, sms_loan_due_7_days, sms_loan_overdue


class Command(BaseCommand):
    help = "Send loan reminders (7-day, 1-day, overdue) to members with active loans."

    def handle(self, *args, **opts):
        today = timezone.localdate()

        # 7-day reminder — due in exactly 7 days.
        in_7 = today + timedelta(days=7)
        due_7 = Loan.objects.filter(
            status=Loan.Status.ACTIVE, due_date=in_7,
        ).select_related("member", "sacco")
        sent_7 = 0
        for loan in due_7:
            if loan.last_reminder_sent_at and \
               loan.last_reminder_sent_at.date() == today:
                continue
            log = sms_loan_due_7_days(loan)
            if log and log.status == log.Status.SENT:
                loan.last_reminder_sent_at = timezone.now()
                loan.save(update_fields=["last_reminder_sent_at"])
                sent_7 += 1

        # 1-day reminder — due tomorrow.
        tomorrow = today + timedelta(days=1)
        due_1 = Loan.objects.filter(
            status=Loan.Status.ACTIVE, due_date=tomorrow,
        ).select_related("member", "sacco")
        sent_1 = 0
        for loan in due_1:
            if loan.last_reminder_sent_at and \
               loan.last_reminder_sent_at.date() == today:
                continue
            log = sms_loan_due_1_day(loan)
            if log and log.status == log.Status.SENT:
                loan.last_reminder_sent_at = timezone.now()
                loan.save(update_fields=["last_reminder_sent_at"])
                sent_1 += 1

        # Overdue — past due date, still outstanding.
        overdue_qs = Loan.objects.filter(
            status=Loan.Status.ACTIVE, due_date__lt=today,
        ).select_related("member", "sacco")
        sent_overdue = 0
        skipped_no_balance = 0
        for loan in overdue_qs:
            if loan.outstanding_balance <= 0:
                skipped_no_balance += 1
                continue
            # Only re-remind every 7 days to avoid spam.
            if loan.last_reminder_sent_at and \
               (timezone.now() - loan.last_reminder_sent_at).days < 7:
                continue
            log = sms_loan_overdue(loan)
            if log and log.status == log.Status.SENT:
                loan.last_reminder_sent_at = timezone.now()
                loan.save(update_fields=["last_reminder_sent_at"])
                sent_overdue += 1

        self.stdout.write(self.style.SUCCESS(
            f"Loan reminders — 7d: {sent_7} sent, "
            f"1d: {sent_1} sent, overdue: {sent_overdue} sent, "
            f"skipped-no-balance: {skipped_no_balance}"
        ))