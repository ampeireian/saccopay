"""Authentication forms: phone + SACCO-code login, forced PIN change."""
from __future__ import annotations

import re

from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.conf import settings as dj_settings

from accounts.managers import derive_username, normalize_phone
from saccos.models import SACCO

User = get_user_model()

# 4 or more digits. Rejects empty, letters, and any length < 4.
PIN_RE = re.compile(r"^\d{4,}$")


class SaccoLoginForm(forms.Form):
    """
    Login is (SACCO code optional) + phone + PIN.
    Super admins leave SACCO code blank; regular users must supply it.
    """

    sacco_code = forms.CharField(
        max_length=16,
        required=False,
        label="SACCO code",
        widget=forms.TextInput(attrs={
            "class": "input",
            "autocomplete": "off",
            "placeholder": "e.g. KLA-402",
            "autocapitalize": "characters",
            "id": "id_sacco_code",
        }),
    )
    phone_number = forms.CharField(
        max_length=20,
        label="Phone number",
        widget=forms.TextInput(attrs={
            "class": "input",
            "autocomplete": "tel",
            "placeholder": "+256 7XX XXX XXX",
            "inputmode": "tel",
            "id": "id_phone_number",
        }),
    )
    pin = forms.CharField(
        label="PIN",
        widget=forms.PasswordInput(attrs={
            "class": "input",
            "autocomplete": "current-password",
            "inputmode": "numeric",
            "id": "id_pin",
        }),
    )

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user = None
        self._sacco = None
        super().__init__(*args, **kwargs)

    # ------------------------------------------------------------------
    # Field validators
    # ------------------------------------------------------------------
    def clean_sacco_code(self) -> str:
        raw = (self.cleaned_data.get("sacco_code") or "").strip().upper()
        if not raw:
            self._sacco = None
            return ""
        try:
            self._sacco = SACCO.objects.get(sacco_code=raw)
        except SACCO.DoesNotExist:
            raise forms.ValidationError("Invalid SACCO code.")
        if not self._sacco.is_active:
            raise forms.ValidationError("This SACCO is not active.")
        return raw

    def clean_phone_number(self) -> str:
        raw = (self.cleaned_data.get("phone_number") or "").strip()
        try:
            return normalize_phone(raw)
        except Exception:
            raise forms.ValidationError("Enter a valid Ugandan phone number.")

    def clean_pin(self) -> str:
        # .strip() tolerates pasted PINs with leading/trailing whitespace.
        pin = (self.cleaned_data.get("pin") or "").strip()
        if not PIN_RE.match(pin):
            raise forms.ValidationError("PIN must be at least 4 digits.")
        return pin

    # ------------------------------------------------------------------
    # Whole-form validation — actual authentication
    # ------------------------------------------------------------------
    def clean(self):
        cleaned = super().clean()
        sacco = self._sacco
        phone = cleaned.get("phone_number")
        pin = cleaned.get("pin")

        if not (phone and pin):
            return cleaned

        # Super-admin path: SACCO is null.
        if sacco is None:
            user = User.objects.filter(
                sacco__isnull=True, phone_number=phone, role="SUPER_ADMIN"
            ).first()
            if user is None:
                authenticate(
                    self.request,
                    username=derive_username(None, phone),
                    password=pin,
                )
                raise forms.ValidationError("Invalid login credentials.")
            if user.is_pin_locked:
                raise forms.ValidationError(
                    f"Account locked until {user.pin_locked_until:%H:%M}."
                )
            authed = authenticate(
                self.request,
                username=derive_username(None, phone),
                password=pin,
            )
            if authed is None:
                user.register_failed_pin()
                raise forms.ValidationError("Invalid PIN.")
            authed.reset_pin_lock()
            self.user = authed
            return cleaned

        # Normal user path (SACCO present).
        user = User.objects.filter(sacco=sacco, phone_number=phone).first()
        if user is None:
            authenticate(
                self.request,
                username=derive_username(sacco, phone),
                password=pin,
            )
            raise forms.ValidationError(
                "Invalid login. Check your SACCO code, phone and PIN."
            )
        if user.is_pin_locked:
            raise forms.ValidationError(
                f"Account locked until {user.pin_locked_until:%H:%M}."
            )
        if not user.is_active:
            raise forms.ValidationError("Your account is disabled. Contact your SACCO.")

        authed = authenticate(
            self.request,
            username=derive_username(sacco, phone),
            password=pin,
        )
        if authed is None:
            user.register_failed_pin()
            remaining = max(0, 5 - (user.failed_pin_attempts or 0))
            if user.is_pin_locked:
                raise forms.ValidationError(
                    f"Too many failed attempts. Account locked for "
                    f"{getattr(dj_settings, 'PIN_LOCKOUT_MINUTES', 15)} minutes."
                )
            raise forms.ValidationError(
                f"Invalid PIN. {remaining} attempt{'s' if remaining != 1 else ''} remaining."
            )
        authed.reset_pin_lock()
        self.user = authed
        return cleaned


class SetPermanentPinForm(forms.Form):
    """
    Forced-change and voluntary-change form.
    Existing PIN is validated by check_password() only — no format assertion.
    New PIN must be 4+ digits and not trivial.
    """

    current_pin = forms.CharField(
        label="Current PIN",
        widget=forms.PasswordInput(attrs={
            "class": "input",
            "inputmode": "numeric",
            "autocomplete": "current-password",
            "id": "id_current_pin",
        }),
    )
    new_pin = forms.CharField(
        label="New PIN",
        min_length=4,
        widget=forms.PasswordInput(attrs={
            "class": "input",
            "inputmode": "numeric",
            "autocomplete": "new-password",
            "id": "id_new_pin",
        }),
        help_text="At least 4 digits. Avoid 1234, 0000, or your phone number.",
    )
    confirm_pin = forms.CharField(
        label="Confirm new PIN",
        widget=forms.PasswordInput(attrs={
            "class": "input",
            "inputmode": "numeric",
            "autocomplete": "new-password",
            "id": "id_confirm_pin",
        }),
    )

    def __init__(self, user=None, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_current_pin(self) -> str:
        # No format assertion — user's existing PIN is authoritative.
        # .strip() handles pasted PINs with whitespace.
        pin = (self.cleaned_data.get("current_pin") or "").strip()
        if not pin:
            raise forms.ValidationError("Enter your current PIN.")
        if self.user and not self.user.check_password(pin):
            raise forms.ValidationError("Current PIN is incorrect.")
        return pin

    def clean_new_pin(self) -> str:
        pin = (self.cleaned_data.get("new_pin") or "").strip()
        if not PIN_RE.match(pin):
            raise forms.ValidationError("PIN must be at least 10 digits.")
        if pin in ("1234", "0000", "1111", "2222", "3333"):
            raise forms.ValidationError("Choose a less obvious PIN.")
        if self.user and self.user.phone_number.endswith(pin[-4:]):
            raise forms.ValidationError("PIN must not match your phone number.")
        return pin

    def clean(self):
        cleaned = super().clean()
        new = cleaned.get("new_pin")
        confirm = cleaned.get("confirm_pin")
        current = cleaned.get("current_pin")
        if new and confirm and new != confirm:
            self.add_error("confirm_pin", "PINs do not match.")
        if new and current and new == current:
            self.add_error("new_pin", "New PIN must differ from your current PIN.")
        return cleaned