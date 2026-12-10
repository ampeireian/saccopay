"""
Run every daily cron job in one process.

Designed for Fly.io and Render free/starter tiers where running three
independent scheduled processes is overkill. Each sub-command dedupes
internally, so running this every day is safe.

Usage:
    python manage.py run_daily_crons
"""
from __future__ import annotations

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = "Run all daily crons in one process."

    def handle(self, *args, **opts):
        today = timezone.localdate()
        self.stdout.write(f"▶ Running daily crons for {today.isoformat()}")

        # 1. Loan reminders — every day
        try:
            self.stdout.write("\n→ send_loan_reminders")
            call_command("send_loan_reminders")
        except Exception as exc:
            self.stderr.write(f"send_loan_reminders failed: {exc}")

        # 2. License warnings — every day (command dedupes internally)
        try:
            self.stdout.write("\n→ send_license_warnings")
            call_command("send_license_warnings")
        except Exception as exc:
            self.stderr.write(f"send_license_warnings failed: {exc}")

        # 3. Monthly summaries — only on the 1st
        if today.day == 1:
            try:
                self.stdout.write("\n→ send_monthly_summaries")
                call_command("send_monthly_summaries")
            except Exception as exc:
                self.stderr.write(f"send_monthly_summaries failed: {exc}")
        else:
            self.stdout.write("\n→ send_monthly_summaries: skipped (not the 1st)")

        self.stdout.write(f"\n✓ Daily crons complete")
