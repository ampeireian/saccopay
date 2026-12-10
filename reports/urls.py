from django.urls import path

from reports.views import (
    LoansCsvView,
    ReportsIndexView,
    SavingsCsvView,
    SavingsPdfView,
)

urlpatterns = [
    path("", ReportsIndexView.as_view(), name="reports_index"),
    path("savings.csv", SavingsCsvView.as_view(), name="reports_savings_csv"),
    path("loans.csv", LoansCsvView.as_view(), name="reports_loans_csv"),
    path("savings.pdf", SavingsPdfView.as_view(), name="reports_savings_pdf"),
]