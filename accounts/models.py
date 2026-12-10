"""User model — phone-based login, tenant-scoped, with sub-roles."""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models
from django.utils import timezone

from .managers import UserManager, derive_username, normalize_phone


class Role(models.TextChoices):
    SUPER_ADMIN = "SUPER_ADMIN", "Platform Owner"
    SACCO_ADMIN = "SACCO_ADMIN", "SACCO Administrator"
    MEMBER = "MEMBER", "Member"


class SubRole(models.TextChoices):
    TREASURER = "TREASURER", "Treasurer"
    CHAIRPERSON = "CHAIRPERSON", "Chairperson"
    AUDITOR = "AUDITOR", "Auditor"


class User(AbstractBaseUser, PermissionsMixin):
    """
    Phone-based login, tenant-scoped.
    `username` is a hidden, globally-unique auth key derived from
    (sacco_code, phone_number) — required by Django because USERNAME_FIELD
    must be globally unique. Users still sign in with phone_number + sacco.
    """

    username = models.CharField(
        max_length=64,
        unique=True,
        editable=False,
        help_text="Internal auth key: '<SACCO_CODE>-<digits>' or 'super-<digits>'.",
    )
    full_name = models.CharField(max_length=150)
    phone_number = models.CharField(
        max_length=20,
        db_index=True,
        help_text="E.164 format, e.g. +256778123456.",
    )
    national_id = models.CharField(max_length=32, blank=True)
    member_number = models.CharField(
        max_length=32,
        blank=True,
        help_text="Unique per SACCO. Auto-generated for members.",
    )

    role = models.CharField(max_length=16, choices=Role.choices, default=Role.MEMBER)
    sub_role = models.CharField(
        max_length=16,
        choices=SubRole.choices,
        blank=True,
        help_text="Only relevant for SACCO_ADMIN users.",
    )

    sacco = models.ForeignKey(
        "saccos.SACCO",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="users",
        help_text="Null only for SUPER_ADMIN.",
    )

    must_change_password = models.BooleanField(
        default=False,
        help_text="Force a PIN change on next login (temp PIN flow).",
    )

    failed_pin_attempts = models.PositiveSmallIntegerField(default=0)
    pin_locked_until = models.DateTimeField(null=True, blank=True)
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS: list[str] = ["full_name", "phone_number"]

    class Meta:
        ordering = ("full_name",)
        constraints = [
            models.UniqueConstraint(
                fields=("sacco", "phone_number"),
                name="uniq_user_sacco_phone",
            ),
            models.UniqueConstraint(
                fields=("sacco", "member_number"),
                condition=~models.Q(member_number=""),
                name="uniq_user_sacco_member_number",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(role="SUPER_ADMIN", sacco__isnull=True)
                    | (~models.Q(role="SUPER_ADMIN") & models.Q(sacco__isnull=False))
                ),
                name="sacco_required_for_non_superadmin",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(role="SACCO_ADMIN", sub_role__in=["TREASURER", "CHAIRPERSON", "AUDITOR"])
                    | ~models.Q(role="SACCO_ADMIN")
                ),
                name="sacco_admin_must_have_subrole",
            ),
        ]
        indexes = [
            models.Index(fields=("sacco", "role"), name="idx_user_sacco_role"),
            models.Index(fields=("sacco", "is_active"), name="idx_user_sacco_active"),
        ]

    def __str__(self) -> str:
        return f"{self.full_name} ({self.phone_number})"

    def save(self, *args, **kwargs):
        if self.phone_number:
            self.phone_number = normalize_phone(self.phone_number)

        # Keep the auth key in sync with (sacco, phone).
        if self.phone_number:
            self.username = derive_username(self.sacco, self.phone_number)

        if self.role != Role.SACCO_ADMIN and self.sub_role:
            self.sub_role = ""
        if self.role == Role.SUPER_ADMIN:
            self.sacco = None
            self.is_staff = True
            self.must_change_password = False

        super().save(*args, **kwargs)

    # ----- Role helpers (unchanged from Phase 2) -----
    @property
    def is_super_admin(self) -> bool:
        return self.role == Role.SUPER_ADMIN

    @property
    def is_sacco_admin(self) -> bool:
        return self.role == Role.SACCO_ADMIN

    @property
    def is_member(self) -> bool:
        return self.role == Role.MEMBER

    @property
    def is_treasurer(self) -> bool:
        return self.role == Role.SACCO_ADMIN and self.sub_role == SubRole.TREASURER

    @property
    def is_chairperson(self) -> bool:
        return self.role == Role.SACCO_ADMIN and self.sub_role == SubRole.CHAIRPERSON

    @property
    def is_auditor(self) -> bool:
        return self.role == Role.SACCO_ADMIN and self.sub_role == SubRole.AUDITOR

    @property
    def role_label(self) -> str:
        if self.role == Role.SACCO_ADMIN and self.sub_role:
            return self.get_sub_role_display()
        return self.get_role_display()

    # ----- PIN lockout (unchanged from Phase 2) -----
    @property
    def is_pin_locked(self) -> bool:
        return bool(self.pin_locked_until and self.pin_locked_until > timezone.now())

    def register_failed_pin(self) -> None:
        max_attempts = getattr(settings, "PIN_MAX_FAILED_ATTEMPTS", 5)
        lock_minutes = getattr(settings, "PIN_LOCKOUT_MINUTES", 15)
        self.failed_pin_attempts = (self.failed_pin_attempts or 0) + 1
        if self.failed_pin_attempts >= max_attempts:
            self.pin_locked_until = timezone.now() + timedelta(minutes=lock_minutes)
        self.save(update_fields=["failed_pin_attempts", "pin_locked_until"])

    def reset_pin_lock(self) -> None:
        self.failed_pin_attempts = 0
        self.pin_locked_until = None
        self.save(update_fields=["failed_pin_attempts", "pin_locked_until"])