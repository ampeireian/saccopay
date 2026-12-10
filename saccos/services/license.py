"""License lifecycle: extend, force-lock, unlock."""
from __future__ import annotations

from datetime import date, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from saccos.models import SACCO
from saccos.services.audit import log_action


@transaction.atomic
def extend_subscription(
    *,
    sacco: SACCO,
    new_expiry: date,
    actor=None,
    request=None,
) -> SACCO:
    """
    Set subscription_expiry, recompute grace_expires_at (via SACCO.save),
    clear is_forced_lock. Returns the updated SACCO.
    """
    if new_expiry < timezone.localdate():
        raise ValueError("New expiry must be today or later.")
    sacco.subscription_expiry = new_expiry
    sacco.is_forced_lock = False
    sacco.last_license_warning_sent_at = None
    sacco.save()

    log_action(
        sacco=sacco,
        actor=actor,
        action="SACCO_LICENSE_EXTENDED",
        target_repr=sacco.name,
        notes=f"New expiry: {new_expiry.isoformat()} · Grace ends: {sacco.grace_expires_at.isoformat()}",
        ip_address=_ip(request),
    )
    return sacco


@transaction.atomic
def force_lock(*, sacco: SACCO, actor=None, reason: str = "", request=None) -> SACCO:
    sacco.is_forced_lock = True
    sacco.save(update_fields=["is_forced_lock", "updated_at"])
    log_action(
        sacco=sacco,
        actor=actor,
        action="SACCO_FORCED_LOCK",
        target_repr=sacco.name,
        notes=reason or "Forced lock by platform owner.",
        ip_address=_ip(request),
    )
    return sacco


@transaction.atomic
def unlock(*, sacco: SACCO, actor=None, request=None) -> SACCO:
    """Clears is_forced_lock only if the subscription window itself is still valid."""
    if sacco.grace_expires_at < timezone.localdate():
        raise ValueError(
            "Cannot unlock: subscription window has fully lapsed. Extend first."
        )
    sacco.is_forced_lock = False
    sacco.save(update_fields=["is_forced_lock", "updated_at"])
    log_action(
        sacco=sacco,
        actor=actor,
        action="SACCO_UNLOCKED",
        target_repr=sacco.name,
        ip_address=_ip(request),
    )
    return sacco


def grace_warning_days() -> list[int]:
    """
    Return the day-offsets *after* expiry at which a warning should fire.
    Matches the spec (Day 0 = grace started, Day 30 = grace ends).
    """
    return [0, 7, 10, 28, 29, 30]


def _ip(request):
    if request is None:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    return xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR")