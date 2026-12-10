"""Send license warning SMS on the spec'd days. Run daily."""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.utils import timezone

from saccos.models import SACCO
from sms.services import sms_license_locked, sms_license_warning


class Command(BaseCommand):
    help = "Send license warning SMS to SACCO admins on the configured days."

    # Day offsets from subscription_expiry at which to warn.
    WARN_DAYS = [0, 7, 10, 28, 29, 30]

    def handle(self, *args, **opts):
        today = timezone.localdate()
        sent = 0
        skipped = 0

        for sacco in SACCO.objects.filter(is_active=True):
            if sacco.is_forced_lock:
                # Force-locked SACCOs have already had their SMS on the lock action.
                continue
            if not sacco.subscription_expiry:
                continue

            days_since_expiry = (today - sacco.subscription_expiry).days
            if days_since_expiry < 0:
                # Not expired yet — nothing to warn.
                continue

            # Only send on the spec'd days.
            if days_since_expiry not in self.WARN_DAYS:
                continue

            # Dedup: don't re-send if we already sent one today.
            if (
                sacco.last_license_warning_sent_at
                and sacco.last_license_warning_sent_at.date() == today
            ):
                continue

            try:
                if days_since_expiry == 30:
                    # Final grace day — send the LOCKED message now.
                    log = sms_license_locked(sacco)
                else:
                    log = sms_license_warning(sacco, days_since_expiry)

                if log and log.status == log.Status.SENT:
                    sacco.last_license_warning_sent_at = timezone.now()
                    sacco.save(update_fields=["last_license_warning_sent_at"])
                    sent += 1
                else:
                    skipped += 1
            except Exception as exc:
                skipped += 1
                self.stdout.write(self.style.WARNING(
                    f"SACCO {sacco.sacco_code}: {exc}"
                ))

        self.stdout.write(self.style.SUCCESS(
            f"License warnings — sent: {sent}, skipped/failed: {skipped}"
        ))