"""SACCO creation + admin provisioning."""
from __future__ import annotations

import secrets
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from django.db import transaction
from django.utils import timezone

from accounts.models import Role, SubRole, User
from saccos.models import SACCO, TempPinDisplay
from saccos.services.audit import log_action


class SaccoCreationResult(NamedTuple):
    sacco: SACCO
    chairperson: User
    chairperson_temp_pin: str
    treasurer: User | None
    treasurer_temp_pin: str | None


def _random_code() -> str:
    """Short 3-letter prefix + 3-digit suffix for collision resistance."""
    return f"SAC-{secrets.randbelow(900) + 100}"


def generate_sacco_code(name: str) -> str:
    """
    Build a candidate SACCO code like 'KLA-402' from the name's initials,
    plus a 3-digit suffix. Loops until unique (max 20 tries) then falls back
    to a random pattern.
    """
    letters = "".join(ch for ch in name.upper() if ch.isalpha())[:3] or "SAC"
    for _ in range(20):
        code = f"{letters}-{secrets.randbelow(900) + 100}"
        if not SACCO.objects.filter(sacco_code=code).exists():
            return code
    return _random_code()


def generate_temp_pin() -> str:
    """4-digit random PIN, zero-padded. Leading zeros are fine."""
    return f"{secrets.randbelow(10000):04d}"


@transaction.atomic
def create_sacco_with_admin(
    *,
    name: str,
    district: str,
    support_phone: str,
    subscription_expiry: date,
    chairperson_name: str,
    chairperson_phone: str,
    treasurer_name: str | None = None,
    treasurer_phone: str | None = None,
    tagline: str = "",
    actor: User | None = None,
    request=None,
) -> SaccoCreationResult:
    """
    Create a SACCO tenant + its Chairperson + optional Treasurer.

    Both admins are created with a temp PIN and must_change_password=True.
    The plaintext PINs are returned *once* — callers must flash them to the
    Super Admin and send SMS before discarding.
    """
    code = generate_sacco_code(name)
    sacco = SACCO.objects.create(
        sacco_code=code,
        name=name.strip(),
        district=district.strip(),
        support_phone=support_phone.strip(),
        subscription_expiry=subscription_expiry,
        tagline=tagline.strip(),
    )

    chair_pin = generate_temp_pin()
    chairperson = User.objects.create_user(
        phone_number=chairperson_phone,
        password=chair_pin,
        full_name=chairperson_name.strip(),
        role=Role.SACCO_ADMIN,
        sub_role=SubRole.CHAIRPERSON,
        sacco=sacco,
        must_change_password=True,
        is_staff=True,  # every SACCO admin can enter Django admin for its tenant
    )
    TempPinDisplay.objects.create(user=chairperson, sacco=sacco, pin_plaintext=chair_pin)

    treasurer = None
    treasurer_pin: str | None = None
    if treasurer_name and treasurer_phone:
        treasurer_pin = generate_temp_pin()
        treasurer = User.objects.create_user(
            phone_number=treasurer_phone,
            password=treasurer_pin,
            full_name=treasurer_name.strip(),
            role=Role.SACCO_ADMIN,
            sub_role=SubRole.TREASURER,
            sacco=sacco,
            must_change_password=True,
            is_staff=True,
        )
        TempPinDisplay.objects.create(user=treasurer, sacco=sacco, pin_plaintext=treasurer_pin)

    log_action(
        sacco=sacco,
        actor=actor,
        action="SACCO_CREATED",
        target_repr=f"{sacco.name} ({sacco.sacco_code})",
        notes=f"Chair: {chairperson.full_name} · Treasurer: {treasurer.full_name if treasurer else '—'}",
        ip_address=_ip(request),
    )

    return SaccoCreationResult(
        sacco=sacco,
        chairperson=chairperson,
        chairperson_temp_pin=chair_pin,
        treasurer=treasurer,
        treasurer_temp_pin=treasurer_pin,
    )


def _ip(request) -> str | None:
    if request is None:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    return xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR")


def next_member_number(sacco: SACCO) -> str:
    """Sequence per-SACCO, e.g. 'M-0001'."""
    count = User.objects.filter(sacco=sacco, role=Role.MEMBER).count()
    return f"M-{count + 1:04d}"