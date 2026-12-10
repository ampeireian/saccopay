"""Savings ledger views — read for everyone, write for Treasurer."""
from __future__ import annotations

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.mixins import (
    CanRecordSavingsMixin,
    CanReverseTransactionMixin,
    SaccoAdminAnyMixin,
)
from ledger.forms import DepositCreateForm, ReverseTransactionForm, WithdrawalCreateForm
from ledger.models import Transaction
from ledger.services.transaction import (
    LedgerError,
    post_transaction,
    reverse_transaction,
)
from saccos.models import SACCO


class TransactionListView(SaccoAdminAnyMixin, View):
    template_name = "ledger/transaction_list.html"

    def get(self, request):
        qs = (
            Transaction.objects
            .filter(sacco=request.sacco)
            .select_related("member", "recorded_by")
            .order_by("-created_at")
        )
        if t := request.GET.get("type"):
            qs = qs.filter(type=t)
        if mid := request.GET.get("member"):
            qs = qs.filter(member_id=mid)
        if q := request.GET.get("q"):
            qs = qs.filter(reference__icontains=q)

        from django.core.paginator import Paginator
        paginator = Paginator(qs, 50)
        page = paginator.get_page(request.GET.get("page") or 1)

        return render(request, self.template_name, {
            "page": page,
            "types": Transaction.Type.choices,
        })


class DepositCreateView(CanRecordSavingsMixin, View):
    template_name = "ledger/deposit_form.html"

    def get(self, request):
        return render(request, self.template_name, {
            "form": DepositCreateForm(sacco=request.sacco),
            "form_type": "deposit",
        })

    def post(self, request):
        form = DepositCreateForm(sacco=request.sacco, data=request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {
                "form": form, "form_type": "deposit",
            }, status=400)

        cd = form.cleaned_data
        try:
            txn = post_transaction(
                sacco=request.sacco,
                member=cd["member"],
                type_=Transaction.Type.SAVINGS_DEPOSIT,
                amount=cd["amount"],
                method=cd["method"],
                reference=cd["reference"],
                notes=cd["notes"],
                occurred_on=cd["occurred_on"],
                recorded_by=request.user,
                request=request,
            )
        except LedgerError as exc:
            messages.error(request, str(exc))
            return render(request, self.template_name, {
                "form": form, "form_type": "deposit",
            }, status=400)

        messages.success(request, f"Deposit recorded: UGX {txn.amount:,.2f}.")
        return redirect("transaction_detail", pk=txn.pk)


class WithdrawalCreateView(CanRecordSavingsMixin, View):
    template_name = "ledger/deposit_form.html"

    def get(self, request):
        return render(request, self.template_name, {
            "form": WithdrawalCreateForm(sacco=request.sacco),
            "form_type": "withdrawal",
        })

    def post(self, request):
        form = WithdrawalCreateForm(sacco=request.sacco, data=request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {
                "form": form, "form_type": "withdrawal",
            }, status=400)

        cd = form.cleaned_data
        try:
            txn = post_transaction(
                sacco=request.sacco,
                member=cd["member"],
                type_=Transaction.Type.WITHDRAWAL,
                amount=cd["amount"],
                method=cd["method"],
                reference=cd["reference"],
                notes=cd["notes"],
                occurred_on=cd["occurred_on"],
                recorded_by=request.user,
                request=request,
            )
        except LedgerError as exc:
            messages.error(request, str(exc))
            return render(request, self.template_name, {
                "form": form, "form_type": "withdrawal",
            }, status=400)

        messages.success(request, f"Withdrawal recorded: UGX {txn.amount:,.2f}.")
        return redirect("transaction_detail", pk=txn.pk)


class TransactionDetailView(SaccoAdminAnyMixin, View):
    template_name = "ledger/transaction_detail.html"

    def get(self, request, pk):
        txn = get_object_or_404(Transaction, pk=pk, sacco=request.sacco)
        return render(request, self.template_name, {
            "txn": txn,
            "reverse_form": ReverseTransactionForm(),
        })


class TransactionReverseView(CanReverseTransactionMixin, View):
    def post(self, request, pk):
        txn = get_object_or_404(Transaction, pk=pk, sacco=request.sacco)
        form = ReverseTransactionForm(data=request.POST)
        if not form.is_valid():
            messages.error(request, "Reversal reason is required.")
            return redirect("transaction_detail", pk=pk)

        try:
            reversal = reverse_transaction(
                original=txn,
                actor=request.user,
                reason=form.cleaned_data["reason"],
                request=request,
            )
        except LedgerError as exc:
            messages.error(request, str(exc))
            return redirect("transaction_detail", pk=pk)

        messages.success(request, f"Reversal posted (row #{reversal.pk}).")
        return redirect("transaction_detail", pk=pk)