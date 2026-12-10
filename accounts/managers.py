"""User manager for phone-based authentication."""
from __future__ import annotations

import re
from typing import Any

from django.contrib.auth.base_user import BaseUserManager
from django.core.exceptions import ValidationError


PHONE_RE = re.compile(r"^\+?256\d{9}$")


def normalize_phone(raw: str | None) -> str:
    """
    Normalize a Ugandan phone number to E.164 (+256XXXXXXXXX).
    Accepts: 0778123456, 778123456, +256778123456, 256778123456.
    """
    if not raw:
        raise ValidationError("Phone number is required.")
    digits = re.sub(r"[^\d+]", "", raw.strip())
    if digits.startswith("+"):
        digits = digits[1:]
    if digits.startswith("0"):
        digits = "256" + digits[1:]
    elif digits.startswith("7") or digits.startswith("3"):
        digits = "256" + digits
    if not digits.startswith("256"):
        digits = "256" + digits
    if not PHONE_RE.match("+" + digits):
        raise ValidationError(f"Invalid Ugandan phone number: {raw!r}")
    return "+" + digits


def derive_username(sacco, phone_number: str) -> str:
    """
    Build a globally-unique auth key for USERNAME_FIELD.

    Super Admin:            "super-256778123456"
    Everyone in a SACCO:    "<SACCO_CODE>-256778123456"
    """
    digits = phone_number.replace("+", "")
    if sacco is None:
        return f"super-{digits}"
    return f"{sacco.sacco_code.upper()}-{digits}"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(
        self,
        phone_number: str,
        password: str | None,
        **extra_fields: Any,
    ):
        if not phone_number:
            raise ValueError("Phone number is required.")
        phone_number = normalize_phone(phone_number)

        role = extra_fields.get("role")
        sacco = extra_fields.get("sacco")

        if role != "SUPER_ADMIN" and sacco is None:
            raise ValueError("Non-superadmin users must be assigned to a SACCO.")

        # Tenant-scoped phone uniqueness (matches DB constraint).
        if role == "SUPER_ADMIN":
            if self.model.objects.filter(
                phone_number=phone_number, sacco__isnull=True
            ).exists():
                raise ValueError("A super admin with this phone number already exists.")
        else:
            if self.model.objects.filter(
                phone_number=phone_number, sacco=sacco
            ).exists():
                raise ValueError("A user with this phone number already exists in this SACCO.")

        extra_fields.setdefault("username", derive_username(sacco, phone_number))
        user = self.model(phone_number=phone_number, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, phone_number: str, password: str | None = None, **extra_fields: Any):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(phone_number, password, **extra_fields)

    def create_superuser(self, phone_number: str, password: str | None = None, **extra_fields: Any):
        extra_fields.setdefault("role", "SUPER_ADMIN")
        extra_fields.setdefault("sacco", None)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("must_change_password", False)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(phone_number, password, **extra_fields)

    def for_sacco(self, sacco):
        return self.get_queryset().filter(sacco=sacco)

    def get_by_sacco_phone(self, sacco, phone_number: str):
        """
        Login lookup used by the auth view: (sacco, phone) → user.
        Never raises — returns None so the view can show a generic error.
        """
        if sacco is None:
            return None
        try:
            phone_number = normalize_phone(phone_number)
        except ValidationError:
            return None
        return self.get_queryset().filter(sacco=sacco, phone_number=phone_number).first()