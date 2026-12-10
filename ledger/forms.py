"""Ledger forms: deposits, withdrawals."""
from __future__ import annotations

from datetime import date

from django import forms

from ledger.models import Transaction


class DepositCreateForm(forms.Form):
    """Treasurer records a member's savings deposit."""

    member = forms.ChoiceField(
        widget=forms.Select(attrs={"class": "select", "id": "id_member"}),
        label="Member",
    )
    amount = forms.DecimalField(
        max_digits=14, decimal_places=2,
        min_value=1,
        widget=forms.NumberInput(attrs={
            "class": "input", "id": "id_amount",
            "placeholder": "0.00", "step": "0.01", "inputmode": "decimal",
        }),
    )
    method = forms.ChoiceField(
        choices=Transaction.Method.choices,
        initial=Transaction.Method.CASH,
        widget=forms.Select(attrs={"class": "select", "id": "id_method"}),
    )
    reference = forms.CharField(
        required=False, max_length=80,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_reference",
            "placeholder": "Optional — MoMo / bank reference",
        }),
    )
    occurred_on = forms.DateField(
        initial=date.today,
        widget=forms.DateInput(attrs={
            "class": "input", "id": "id_occurred_on", "type": "date",
        }),
    )
    notes = forms.CharField(
        required=False, max_length=255,
        widget=forms.TextInput(attrs={"class": "input", "id": "id_notes"}),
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


class WithdrawalCreateForm(DepositCreateForm):
    """Same shape as deposit but withdrawals validate balance in the service."""


class ReverseTransactionForm(forms.Form):
    reason = forms.CharField(
        max_length=255,
        widget=forms.TextInput(attrs={
            "class": "input", "id": "id_reverse_reason",
            "placeholder": "Reason for reversal (required)",
        }),
    )