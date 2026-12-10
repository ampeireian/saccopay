"""Loans views — create + repay are Treasurer; approve + reject are Chairperson."""
from __future__ import annotations

from decimal import Decimal

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.mixins import (
    CanApproveLoanMixin,
    CanCreateLoanMixin,
    CanRecordRepaymentMixin,
    CanReverseTransactionMixin,
    SaccoAdminAnyMixin,
)
from accounts.models import Role
from loans.forms import (
    LoanCreateForm,
    LoanRejectForm,
    LoanRepayForm,
    ReverseRepaymentForm,
)
from loans.models import Loan, LoanRepayment
from loans.services.loan import (
    LoanError,
    approve_loan,
    create_loan,
    record_repayment,
    reject_loan,
    reverse_repayment,
)


class LoanListView(SaccoAdminAnyMixin, View):
    template_name = "loans/loan_list.html"

    def get(self, request):
        qs = (
            Loan.objects
            .filter(sacco=request.sacco)
            .select_related("member")
            .order_by("-created_at")
        )
        status = request.GET.get("status") or ""
        if status:
            qs = qs.filter(status=status)

        from django.core.paginator import Paginator
        paginator = Paginator(qs, 50)
        page = paginator.get_page(request.GET.get("page") or 1)

        pending_count = Loan.objects.filter(
            sacco=request.sacco, status=Loan.Status.PENDING_APPROVAL
        ).count()

        return render(request, self.template_name, {
            "page": page,
            "statuses": Loan.Status.choices,
            "current_status": status,
            "pending_count": pending_count,
        })


class LoanCreateView(CanCreateLoanMixin, View):
    template_name = "loans/loan_form.html"

    def get(self, request):
        return render(request, self.template_name, {"form": LoanCreateForm(sacco=request.sacco)})

    def post(self, request):
        form = LoanCreateForm(sacco=request.sacco, data=request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=400)

        cd = form.cleaned_data
        try:
            loan = create_loan(
                sacco=request.sacco,
                member=cd["member"],
                principal=cd["principal"],
                interest_rate=cd["interest_rate"],
                due_date=cd["due_date"],
                created_by=request.user,
                request=request,
            )
        except LoanError as exc:
            messages.error(request, str(exc))
            return render(request, self.template_name, {"form": form}, status=400)

        messages.success(
            request,
            f"Loan {loan.loan_number} created — pending Chairperson approval.",
        )
        return redirect("loan_detail", pk=loan.pk)


class LoanDetailView(SaccoAdminAnyMixin, View):
    template_name = "loans/loan_detail.html"

    def get(self, request, pk):
        loan = get_object_or_404(Loan, pk=pk, sacco=request.sacco)
        return render(request, self.template_name, {
            "loan": loan,
            "repay_form": LoanRepayForm(),
            "reject_form": LoanRejectForm(),
            "reverse_form": ReverseRepaymentForm(),
            "schedule": loan.build_schedule(installments=4) if loan.status == Loan.Status.ACTIVE else [],
        })


class LoanApproveView(CanApproveLoanMixin, View):
    def post(self, request, pk):
        loan = get_object_or_404(Loan, pk=pk, sacco=request.sacco)
        try:
            approve_loan(loan=loan, approver=request.user, request=request)
        except LoanError as exc:
            messages.error(request, str(exc))
            return redirect("loan_detail", pk=pk)
        messages.success(request, f"Loan {loan.loan_number} approved and disbursed.")
        return redirect("loan_detail", pk=pk)


class LoanRejectView(CanApproveLoanMixin, View):
    def post(self, request, pk):
        loan = get_object_or_404(Loan, pk=pk, sacco=request.sacco)
        form = LoanRejectForm(data=request.POST)
        if not form.is_valid():
            messages.error(request, "Rejection reason is required.")
            return redirect("loan_detail", pk=pk)
        try:
            reject_loan(
                loan=loan,
                rejector=request.user,
                reason=form.cleaned_data["rejection_reason"],
                request=request,
            )
        except LoanError as exc:
            messages.error(request, str(exc))
            return redirect("loan_detail", pk=pk)
        messages.success(request, f"Loan {loan.loan_number} rejected.")
        return redirect("loan_detail", pk=pk)


class LoanRepayView(CanRecordRepaymentMixin, View):
    def post(self, request, pk):
        loan = get_object_or_404(Loan, pk=pk, sacco=request.sacco)
        form = LoanRepayForm(data=request.POST)
        if not form.is_valid():
            messages.error(request, "Invalid repayment details.")
            return redirect("loan_detail", pk=pk)
        try:
            record_repayment(
                loan=loan,
                amount=form.cleaned_data["amount"],
                method=form.cleaned_data["method"],
                reference=form.cleaned_data["reference"],
                notes=form.cleaned_data["notes"],
                paid_on=form.cleaned_data["paid_on"],
                recorded_by=request.user,
                request=request,
            )
        except LoanError as exc:
            messages.error(request, str(exc))
            return redirect("loan_detail", pk=pk)
        messages.success(request, f"Repayment recorded for loan {loan.loan_number}.")
        return redirect("loan_detail", pk=pk)


class LoanRepaymentReverseView(CanReverseTransactionMixin, View):
    def post(self, request, pk, repayment_id):
        loan = get_object_or_404(Loan, pk=pk, sacco=request.sacco)
        rep = get_object_or_404(LoanRepayment, pk=repayment_id, loan=loan)
        form = ReverseRepaymentForm(data=request.POST)
        if not form.is_valid():
            messages.error(request, "Reason is required.")
            return redirect("loan_detail", pk=pk)
        try:
            reverse_repayment(
                repayment=rep,
                actor=request.user,
                reason=form.cleaned_data["reason"],
                request=request,
            )
        except LoanError as exc:
            messages.error(request, str(exc))
            return redirect("loan_detail", pk=pk)
        messages.success(request, "Repayment reversed.")
        return redirect("loan_detail", pk=pk)