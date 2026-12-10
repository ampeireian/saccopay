from django.urls import path

from loans.views import (
    LoanApproveView,
    LoanCreateView,
    LoanDetailView,
    LoanListView,
    LoanRejectView,
    LoanRepaymentReverseView,
    LoanRepayView,
)

urlpatterns = [
    path("", LoanListView.as_view(), name="loan_list"),
    path("new/", LoanCreateView.as_view(), name="loan_create"),
    path("<int:pk>/", LoanDetailView.as_view(), name="loan_detail"),
    path("<int:pk>/approve/", LoanApproveView.as_view(), name="loan_approve"),
    path("<int:pk>/reject/", LoanRejectView.as_view(), name="loan_reject"),
    path("<int:pk>/repay/", LoanRepayView.as_view(), name="loan_repay"),
    path("<int:pk>/repayments/<int:repayment_id>/reverse/", LoanRepaymentReverseView.as_view(), name="repayment_reverse"),
]