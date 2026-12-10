"""Loan forms: creation, repayment."""
from __future__ import annotations

from datetime import date, timedelta

from django import forms

from loans.models import LoanRepayment


class LoanCreateForm(forms.Form):
    """Treasurer creates a loan — status is forced to PENDING_APPROVAL."""

    member = forms.ChoiceField(
        widget=forms.Select(attrs={"class": "select", "id": "id_member"}),
        label="Member",
    )
    principal = forms.DecimalField(
        max_digits=14, decimal_places=2, min_value=1,
        widget=forms.NumberInput(attrs={
            "class": "input", "id": "id_principal",
            "placeholder": "0.00", "step": "0.01", "inputmode": "decimal",
        }),
    )
    interest_rate = forms.DecimalField(
        max_digits=5, decimal_places=2, min_value=0, initial="10.00",
        widget=forms.NumberInput(attrs={
            "class": "input", "id": "id_interest_rate",
            "step": "0.01", "inputmode": "decimal",
        }),
        help_text="Percentage, e.g. 10 = 10%.",
    )
    due_date = forms.DateField(
        initial=lambda: date.today() + timedelta(days=30),
        widget=forms.DateInput(attrs={
            "class": "input", "id": "id_due_date", "type": "date",
        }),
    )

    def __init__(self, sacco=None, *args, **kwargs):
        self.sacco = sacco
        super().__init__(*args, **kwargs)
        if sacco:
            from accounts.models import Role
            choices = [(u.id, f"{u.full_name} ({u.member_number or u.phone_number})")
                       for u in sacco.users.filter(role=Role.MEMBER).order_by("full_name")]
            self.fields["member"].choices = [("", "Select member…")] + choices

    def clean_member(self):
        mid = self.cleaned_data.get("member")
        if not mid:
            raise forms.ValidationError("Select a member.")
        try:
            mid_int = int(mid)
        except (TypeError, ValueError):
            raise forms.ValidationError("Select a valid member.")
        from accounts.models import User, Role
        try:
            return User.objects.get(pk=mid_int, sacco=self.sacco, role=Role.MEMBER)
        except User.DoesNotExist:
            raise forms.ValidationError("Member not found in this SACCO.")

    def clean_due_date(self):
        d = self.cleaned_data["due_date"]
        if d <= date.today():
            raise forms.ValidationError("Due date must be in the future.")
        return d


class LoanRepayForm(forms.Form):
    amount = forms.DecimalField(
        max_digits=14, decimal_places=2, min_value=1,
        widget=forms.NumberInput(attrs={
            "class": "input", "id": "id_amount",
            "placeholder": "0.00", "step": "0.01", "inputmode": "decimal",
        }),
    )
    method = forms.ChoiceField(
        choices=LoanRepayment.Method.choices,
        initial=LoanRepayment.Method.CASH,
        widget=forms.Select(attrs={"class": "select", "id": "id_method"}),
    )
    reference = forms.CharField(
        required=False, max_length=80,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_reference",
            "placeholder": "Optional MoMo / bank reference",
        }),
    )
    paid_on = forms.DateField(
        initial=date.today,
        widget=forms.DateInput(attrs={
            "class": "input", "id": "id_paid_on", "type": "date",
        }),
    )
    notes = forms.CharField(
        required=False, max_length=255,
        widget=forms.TextInput(attrs={"class": "input", "id": "id_notes"}),
    )


class LoanRejectForm(forms.Form):
    rejection_reason = forms.CharField(
        widget=forms.Textarea(attrs={
            "class": "textarea", "id": "id_rejection_reason", "rows": 3,
        }),
        help_text="Chairperson only. This will be visible to the treasurer.",
    )


class ReverseRepaymentForm(forms.Form):
    reason = forms.CharField(
        max_length=255,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_reverse_reason",
            "placeholder": "Reason for reversal (required)",
        }),
    )