from django.urls import path

from ledger.views import (
    DepositCreateView,
    TransactionDetailView,
    TransactionListView,
    TransactionReverseView,
    WithdrawalCreateView,
)

urlpatterns = [
    path("", TransactionListView.as_view(), name="transaction_list"),
    path("deposit/", DepositCreateView.as_view(), name="deposit_create"),
    path("withdraw/", WithdrawalCreateView.as_view(), name="withdrawal_create"),
    path("<int:pk>/", TransactionDetailView.as_view(), name="transaction_detail"),
    path("<int:pk>/reverse/", TransactionReverseView.as_view(), name="transaction_reverse"),
]