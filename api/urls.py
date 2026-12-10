"""DRF API URLs. Every endpoint is under /api/v1/."""
from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from api.views import (
    AnalyticsLoanPortfolioView,
    AnalyticsMemberGrowthView,
    AnalyticsRankingsView,
    AnalyticsSavingsTrendView,
    AnalyticsTopSaversView,
    AnnouncementListView,
    DashboardSummaryView,
    LoanListView,
    LoginView,
    MemberAnnouncementCreateView,
    MeView,
    SetNewPinView,
    TransactionListView,
    health_api,
)

urlpatterns = [
    path("health/", health_api, name="api_health"),
    path("login/", LoginView.as_view(), name="api_login"),
    path("token/refresh/", TokenRefreshView.as_view(), name="api_token_refresh"),

    path("me/", MeView.as_view(), name="api_me"),
    path("me/set-pin/", SetNewPinView.as_view(), name="api_set_pin"),
    path("me/dashboard/", DashboardSummaryView.as_view(), name="api_dashboard"),
    path("me/transactions/", TransactionListView.as_view(), name="api_transactions"),
    path("me/loans/", LoanListView.as_view(), name="api_loans"),
    path("me/announcements/", AnnouncementListView.as_view(), name="api_announcements"),
    path("me/announcements/new/", MemberAnnouncementCreateView.as_view(), name="api_announcement_create"),

    path("analytics/savings-trend/", AnalyticsSavingsTrendView.as_view(), name="api_savings_trend"),
    path("analytics/loan-portfolio/", AnalyticsLoanPortfolioView.as_view(), name="api_loan_portfolio"),
    path("analytics/member-growth/", AnalyticsMemberGrowthView.as_view(), name="api_member_growth"),
    path("analytics/top-savers/", AnalyticsTopSaversView.as_view(), name="api_top_savers"),
    path("analytics/rankings/", AnalyticsRankingsView.as_view(), name="api_rankings"),
]