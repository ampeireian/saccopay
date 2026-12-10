"""SACCO tenant, license state, audit log, announcements, SMS records."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class SACCO(models.Model):
    """
    Tenant root. Every financial row references one of these.
    License lifecycle:
        subscription_expiry  --(grace period)-->  grace_expires_at  --> LOCKOUT
        is_forced_lock = True bypasses everything and locks immediately.
    """

    sacco_code = models.CharField(
        max_length=16,
        unique=True,
        help_text="Uppercase unique code, e.g. KLA-402.",
    )
    name = models.CharField(max_length=120)
    district = models.CharField(max_length=80, blank=True)
    support_phone = models.CharField(
        max_length=20,
        blank=True,
        help_text="Member-facing phone; shown when a member forgets their PIN.",
    )

    # ---------- License ----------
    subscription_expiry = models.DateField(
        help_text="Date the paid subscription ends; grace starts the next day."
    )
    grace_expires_at = models.DateField(
        editable=False,
        help_text="Auto-computed = subscription_expiry + LICENSE_GRACE_DAYS.",
    )
    is_forced_lock = models.BooleanField(
        default=False,
        help_text="Super-admin emergency lock. Overrides the date computation.",
    )
    last_license_warning_sent_at = models.DateTimeField(null=True, blank=True)

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    tagline = models.CharField(max_length=160, blank=True)

    class Meta:
        ordering = ("name",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(subscription_expiry__isnull=False),
                name="sacco_subscription_expiry_required",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.sacco_code})"

    def save(self, *args, **kwargs):
        if self.sacco_code:
            self.sacco_code = self.sacco_code.upper().strip()
        if self.subscription_expiry:
            self.grace_expires_at = self.subscription_expiry + timedelta(
                days=getattr(settings, "LICENSE_GRACE_DAYS", 30)
            )
        super().save(*args, **kwargs)

    @property
    def today(self) -> date:
        return timezone.localdate()

    @property
    def is_locked_out(self) -> bool:
        if not self.is_active:
            return True
        if self.is_forced_lock:
            return True
        if not self.grace_expires_at:
            return True
        return self.today > self.grace_expires_at

    @property
    def is_in_grace_period(self) -> bool:
        if not self.subscription_expiry or not self.grace_expires_at:
            return False
        return self.subscription_expiry < self.today <= self.grace_expires_at

    @property
    def is_active_subscription(self) -> bool:
        if not self.subscription_expiry:
            return False
        return self.today <= self.subscription_expiry

    @property
    def days_until_lockout(self) -> int:
        if not self.grace_expires_at:
            return 0
        return max(0, (self.grace_expires_at - self.today).days)

    @property
    def days_since_expiry(self) -> int:
        if not self.subscription_expiry:
            return 0
        return max(0, (self.today - self.subscription_expiry).days)

    @property
    def license_status(self) -> str:
        if self.is_forced_lock:
            return "FORCED_LOCK"
        if self.is_locked_out:
            return "LOCKED"
        if self.is_in_grace_period:
            return "GRACE"
        return "ACTIVE"

    @property
    def license_status_label(self) -> str:
        return {
            "FORCED_LOCK": "LOCKED (forced)",
            "LOCKED": "LOCKED",
            "GRACE": "GRACE",
            "ACTIVE": "ACTIVE",
        }[self.license_status]


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------
class AuditLog(models.Model):
    """IMMUTABLE. One row per state-changing action."""

    class Action(models.TextChoices):
        SACCO_CREATED = "SACCO_CREATED", "SACCO created"
        SACCO_LICENSE_EXTENDED = "SACCO_LICENSE_EXTENDED", "License extended"
        SACCO_FORCED_LOCK = "SACCO_FORCED_LOCK", "Forced lock"
        SACCO_UNLOCKED = "SACCO_UNLOCKED", "Unlocked"
        USER_CREATED = "USER_CREATED", "User created"
        PIN_RESET = "PIN_RESET", "PIN reset"
        DEPOSIT = "DEPOSIT", "Savings deposit"
        WITHDRAWAL = "WITHDRAWAL", "Withdrawal"
        SHARE_PURCHASE = "SHARE_PURCHASE", "Share purchase"
        REVERSAL = "REVERSAL", "Transaction reversed"
        LOAN_CREATED = "LOAN_CREATED", "Loan created"
        LOAN_APPROVED = "LOAN_APPROVED", "Loan approved"
        LOAN_REJECTED = "LOAN_REJECTED", "Loan rejected"
        LOAN_REPAYMENT = "LOAN_REPAYMENT", "Loan repayment"
        LOAN_REPAYMENT_REVERSED = "LOAN_REPAYMENT_REVERSED", "Repayment reversed"
        LOGIN_FAILED = "LOGIN_FAILED", "Login failed"
        LICENSE_WARNING_SENT = "LICENSE_WARNING_SENT", "License warning sent"
        SMS_CUSTOM_SENT = "SMS_CUSTOM_SENT", "Custom SMS sent"
        MEMBER_ANNOUNCEMENT = "MEMBER_ANNOUNCEMENT", "Member announcement"

    sacco = models.ForeignKey(SACCO, on_delete=models.CASCADE, related_name="audit_logs")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_actions",
    )
    action = models.CharField(max_length=40, choices=Action.choices)
    target_repr = models.CharField(max_length=200, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("sacco", "-created_at"), name="idx_audit_sacco_time"),
            models.Index(fields=("sacco", "action"), name="idx_audit_sacco_action"),
        ]

    def __str__(self) -> str:
        return f"[{self.sacco.sacco_code}] {self.action} @ {self.created_at:%Y-%m-%d %H:%M}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise RuntimeError("AuditLog is immutable; append a new row instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditLog is immutable; rows cannot be deleted.")


# ---------------------------------------------------------------------------
# Admin-published announcements
# ---------------------------------------------------------------------------
class Announcement(models.Model):
    sacco = models.ForeignKey(SACCO, on_delete=models.CASCADE, related_name="announcements")
    title = models.CharField(max_length=160)
    body = models.TextField()
    is_pinned = models.BooleanField(default=False)
    published_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="announcements",
    )

    class Meta:
        ordering = ("-is_pinned", "-published_at")
        indexes = [
            models.Index(fields=("sacco", "-published_at"), name="idx_ann_sacco_time"),
        ]

    def __str__(self) -> str:
        return f"{self.title}"


# ---------------------------------------------------------------------------
# Member-posted announcements
# ---------------------------------------------------------------------------
class MemberAnnouncement(models.Model):
    """
    Member-posted announcements. Visible to all members of the SACCO.
    Members can only edit/delete their own posts.
    """

    class Tag(models.TextChoices):
        GENERAL = "GENERAL", "General"
        QUESTION = "QUESTION", "Question"
        NOTICE = "NOTICE", "Notice"
        EVENT = "EVENT", "Event"
        MEETING = "MEETING", "Meeting"
        URGENT = "URGENT", "Urgent"

    sacco = models.ForeignKey(
        SACCO, on_delete=models.CASCADE, related_name="member_announcements"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="member_announcements",
    )
    title = models.CharField(max_length=160)
    body = models.TextField()
    tag = models.CharField(max_length=16, choices=Tag.choices, default=Tag.GENERAL)
    is_pinned = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-is_pinned", "-created_at")
        indexes = [
            models.Index(fields=("sacco", "-created_at"), name="idx_member_ann_time"),
            models.Index(fields=("sacco", "author"), name="idx_member_ann_author"),
        ]

    def __str__(self) -> str:
        return f"[{self.tag}] {self.title} — {self.author.full_name}"


# ---------------------------------------------------------------------------
# SMS templates + logs
# ---------------------------------------------------------------------------
class SmsTemplate(models.Model):
    name = models.CharField(max_length=48, unique=True)
    body = models.TextField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)

    def __str__(self) -> str:
        return self.name


class SmsLog(models.Model):
    class Provider(models.TextChoices):
        AFRICAS_TALKING = "AT", "Africa's Talking"
        NONE = "NONE", "No provider"

    class Status(models.TextChoices):
        QUEUED = "QUEUED", "Queued"
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"
        SKIPPED = "SKIPPED", "Skipped"

    sacco = models.ForeignKey(
        SACCO,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="sms_logs",
        help_text="Null for platform-level SMS (rare).",
    )
    phone = models.CharField(max_length=20, db_index=True)
    message = models.TextField()
    template_name = models.CharField(max_length=48, blank=True)
    provider = models.CharField(max_length=8, choices=Provider.choices, default=Provider.AFRICAS_TALKING)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.QUEUED)
    cost = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    message_id = models.CharField(max_length=80, blank=True)
    error = models.TextField(blank=True)
    sent_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("sacco", "-created_at"), name="idx_smslog_sacco_time"),
            models.Index(fields=("phone", "-created_at"), name="idx_smslog_phone_time"),
            models.Index(fields=("status",), name="idx_smslog_status"),
        ]

    def __str__(self) -> str:
        return f"{self.phone} · {self.status} · {self.template_name or self.message[:30]}"


# ---------------------------------------------------------------------------
# Temp PIN display
# ---------------------------------------------------------------------------
class TempPinDisplay(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="temp_pin_displays",
    )
    sacco = models.ForeignKey(SACCO, on_delete=models.CASCADE, related_name="temp_pin_displays")
    pin_plaintext = models.CharField(max_length=8)
    created_at = models.DateTimeField(default=timezone.now)
    viewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)