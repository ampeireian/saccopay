"""Root URL configuration for SaccoPay."""
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView
from saccos.views_cron import run_daily_crons
urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("saccos/", include("saccos.urls")),
    path("ledger/", include("ledger.urls")),
    path("loans/", include("loans.urls")),
    path("reports/", include("reports.urls")),
    path("analytics/", include("analytics.urls")),
    path("superadmin/", include("saccos.urls_superadmin")),
    path("me/", include("accounts.urls_member")),
    path("api/v1/", include("api.urls")),
    path("", RedirectView.as_view(url="/accounts/login/", permanent=False)),
]

handler403 = "saccos.views.permission_denied_view"

urlpatterns += [
    path("cron/run-daily/", run_daily_crons, name="cron_run_daily"),
]