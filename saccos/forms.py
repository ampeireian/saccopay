"""SACCO forms: super-admin, member management, announcements, custom SMS."""
from __future__ import annotations

from datetime import date

from django import forms

from accounts.managers import normalize_phone


def _date_input(**extra):
    return forms.DateInput(attrs={"class": "input", "type": "date", **extra})


class SaccoCreateForm(forms.Form):
    name = forms.CharField(
        max_length=120,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_name",
            "placeholder": "Kampala Teachers SACCO",
        }),
    )
    district = forms.CharField(
        max_length=80,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_district", "placeholder": "Kampala",
        }),
    )
    support_phone = forms.CharField(
        max_length=20,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_support_phone",
            "placeholder": "+256 7XX XXX XXX", "inputmode": "tel",
        }),
    )
    subscription_expiry = forms.DateField(
        widget=_date_input(id="id_subscription_expiry"),
        help_text="Date the paid subscription ends. 30-day grace follows.",
    )

    chairperson_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": "input", "id": "id_chairperson_name"}),
    )
    chairperson_phone = forms.CharField(
        max_length=20,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_chairperson_phone", "inputmode": "tel",
        }),
    )

    treasurer_name = forms.CharField(
        max_length=150, required=False,
        widget=forms.TextInput(attrs={"class": "input", "id": "id_treasurer_name"}),
    )
    treasurer_phone = forms.CharField(
        max_length=20, required=False,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_treasurer_phone", "inputmode": "tel",
        }),
    )

    tagline = forms.CharField(
        max_length=160, required=False,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_tagline", "placeholder": "Optional",
        }),
    )

    def clean_subscription_expiry(self):
        d = self.cleaned_data["subscription_expiry"]
        if d < date.today():
            raise forms.ValidationError("Subscription expiry cannot be in the past.")
        return d

    def clean_support_phone(self):
        try:
            return normalize_phone(self.cleaned_data["support_phone"])
        except Exception:
            raise forms.ValidationError("Enter a valid Ugandan support phone.")

    def clean_chairperson_phone(self):
        try:
            return normalize_phone(self.cleaned_data["chairperson_phone"])
        except Exception:
            raise forms.ValidationError("Enter a valid Ugandan phone for the chairperson.")

    def clean_treasurer_phone(self):
        val = self.cleaned_data.get("treasurer_phone")
        if not val:
            return ""
        try:
            return normalize_phone(val)
        except Exception:
            raise forms.ValidationError("Enter a valid Ugandan phone for the treasurer.")

    def clean(self):
        cleaned = super().clean()
        tn = (cleaned.get("treasurer_name") or "").strip()
        tp = cleaned.get("treasurer_phone") or ""
        if bool(tn) != bool(tp):
            raise forms.ValidationError(
                "Provide both treasurer name and phone, or neither."
            )
        cp = cleaned.get("chairperson_phone")
        if cp and tp and cp == tp:
            raise forms.ValidationError(
                "Chairperson and Treasurer must have different phones."
            )
        return cleaned


class ExtendSubscriptionForm(forms.Form):
    new_expiry = forms.DateField(widget=_date_input(id="id_new_expiry"))

    def clean_new_expiry(self):
        d = self.cleaned_data["new_expiry"]
        if d < date.today():
            raise forms.ValidationError("New expiry must be today or later.")
        return d


class ForceLockForm(forms.Form):
    reason = forms.CharField(
        required=False, max_length=300,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_reason",
            "placeholder": "Optional — logged in audit trail",
        }),
    )


class MemberCreateForm(forms.Form):
    full_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_full_name",
            "placeholder": "Mary Nakato",
        }),
    )
    phone_number = forms.CharField(
        max_length=20,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_phone_number",
            "placeholder": "+256 7XX XXX XXX", "inputmode": "tel",
        }),
    )
    national_id = forms.CharField(
        max_length=32, required=False,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_national_id",
            "placeholder": "Optional",
        }),
    )
    member_number = forms.CharField(
        max_length=32, required=False,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_member_number",
            "placeholder": "Auto-generated if blank",
        }),
    )

    def __init__(self, sacco=None, *args, **kwargs):
        self.sacco = sacco
        super().__init__(*args, **kwargs)

    def clean_phone_number(self):
        raw = (self.cleaned_data.get("phone_number") or "").strip()
        try:
            return normalize_phone(raw)
        except Exception:
            raise forms.ValidationError("Enter a valid Ugandan phone number.")

    def clean(self):
        cleaned = super().clean()
        phone = cleaned.get("phone_number")
        if self.sacco and phone:
            from accounts.models import User
            if User.objects.filter(sacco=self.sacco, phone_number=phone).exists():
                self.add_error(
                    "phone_number",
                    "A user with this phone already exists in this SACCO.",
                )
        return cleaned


class MemberPinResetForm(forms.Form):
    confirm = forms.BooleanField(
        required=True,
        widget=forms.CheckboxInput(attrs={"id": "id_confirm"}),
        label="I understand the old PIN will stop working immediately.",
    )


class AnnouncementForm(forms.Form):
    title = forms.CharField(
        max_length=160,
        widget=forms.TextInput(attrs={"class": "input", "id": "id_title"}),
    )
    body = forms.CharField(
        widget=forms.Textarea(attrs={
            "class": "textarea", "id": "id_body", "rows": 5,
        }),
    )
    is_pinned = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={"id": "id_is_pinned"}),
        label="Pin to top of member announcements",
    )


class SendCustomSmsForm(forms.Form):
    recipient = forms.ChoiceField(
        widget=forms.Select(attrs={"class": "select", "id": "id_recipient"}),
        label="Send to",
    )
    body = forms.CharField(
        max_length=300,
        widget=forms.Textarea(attrs={
            "class": "textarea", "id": "id_body", "rows": 4,
            "placeholder": "e.g. Your savings deposit was adjusted. Contact the treasurer.",
        }),
        help_text="Max 300 characters. Will be prefixed with the SACCO name.",
    )

    def __init__(self, sacco=None, *args, **kwargs):
        self.sacco = sacco
        super().__init__(*args, **kwargs)
        if sacco:
            from accounts.models import Role
            members = list(
                sacco.users
                .filter(role=Role.MEMBER)
                .order_by("full_name")
                .values_list("id", "full_name", "phone_number", "member_number")
            )
            choices = [("", "All members")]
            for mid, name, phone, member_number in members:
                label = f"{name} ({member_number or phone})"
                choices.append((str(mid), label))
            self.fields["recipient"].choices = choices

    def clean_body(self):
        body = (self.cleaned_data.get("body") or "").strip()
        if not body:
            raise forms.ValidationError("Message body is required.")
        if len(body) > 300:
            raise forms.ValidationError("Message must be 300 characters or fewer.")
        return body


# =========================================================================
# Member announcements (Phase 7)
# =========================================================================
class MemberAnnouncementForm(forms.Form):
    title = forms.CharField(
        max_length=160,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_title",
            "placeholder": "e.g. Group meeting this Saturday",
        }),
    )
    body = forms.CharField(
        widget=forms.Textarea(attrs={
            "class": "textarea", "id": "id_body", "rows": 5,
            "placeholder": "Your message...",
        }),
    )
    tag = forms.ChoiceField(
        choices=[
            ("GENERAL", "General"),
            ("QUESTION", "Question"),
            ("NOTICE", "Notice"),
            ("EVENT", "Event"),
            ("MEETING", "Meeting"),
            ("URGENT", "Urgent"),
        ],
        initial="GENERAL",
        widget=forms.Select(attrs={"class": "select", "id": "id_tag"}),
    )

    def clean_body(self):
        body = (self.cleaned_data.get("body") or "").strip()
        if len(body) < 5:
            raise forms.ValidationError("Message must be at least 5 characters.")
        if len(body) > 2000:
            raise forms.ValidationError("Message must be 2000 characters or fewer.")
        return body