"""
Run every daily cron job in one process.

Designed for Render's Free tier, which allows only 1 cron job.
Each sub-command handles its own dedup (last_reminder_sent_at /
last_license_warning_sent_at / per-month checks), so running this
every day at 08:00 EAT will:
  - send loan reminders for loans due in 7d, 1d, or overdue
  - send license warnings on the exact spec'd days (0/7/10/28/29/30)
  - send monthly summaries ONLY on the 1st of the month

Running this on a day when a sub-command has nothing to do is a
cheap no-op (~50ms, one query).
"""
from __future__ import annotations

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = "Run all daily crons in one process (Render Free tier — 1 cron job)."

    def handle(self, *args, **opts):
        today = timezone.localdate()
        self.stdout.write(f"▶ Running daily crons for {today.isoformat()}")

        # 1. Loan reminders — every day.
        try:
            self.stdout.write("\n→ send_loan_reminders")
            call_command("send_loan_reminders")
        except Exception as exc:
            self.stderr.write(self.style.ERROR(f"send_loan_reminders failed: {exc}"))

        # 2. License warnings — every day (the command dedupes internally).
        try:
            self.stdout.write("\n→ send_license_warnings")
            call_command("send_license_warnings")
        except Exception as exc:
            self.stderr.write(self.style.ERROR(f"send_license_warnings failed: {exc}"))

        # 3. Monthly summaries — only on the 1st.
        if today.day == 1:
            try:
                self.stdout.write("\n→ send_monthly_summaries")
                call_command("send_monthly_summaries")
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f"send_monthly_summaries failed: {exc}"))
        else:
            self.stdout.write("\n→ send_monthly_summaries: skipped (not the 1st)")

        self.stdout.write(self.style.SUCCESS(f"\n✓ Daily crons complete"))