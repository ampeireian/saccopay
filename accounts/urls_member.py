"""Member portal URLs."""
from django.urls import path

from accounts.views import (
    MemberAnalyticsView,
    MemberAnnouncementCreateView,
    MemberAnnouncementDeleteView,
    MemberAnnouncementListView,
    MemberHomeView,
    MemberLicenseExpiredView,
    MemberLoansView,
    MemberProfileView,
    MemberRankingsView,
    MemberSavingsView,
    member_statement_csv,
    member_statement_pdf,
)

urlpatterns = [
    path("", MemberHomeView.as_view(), name="member_home"),
    path("savings/", MemberSavingsView.as_view(), name="member_savings"),
    path("loans/", MemberLoansView.as_view(), name="member_loans"),
    path("profile/", MemberProfileView.as_view(), name="member_profile"),
    path("analytics/", MemberAnalyticsView.as_view(), name="member_analytics"),
    path("rankings/", MemberRankingsView.as_view(), name="member_rankings"),
    path("announcements/", MemberAnnouncementListView.as_view(), name="member_announcements"),
    path("announcements/new/", MemberAnnouncementCreateView.as_view(), name="member_announcement_create"),
    path("announcements/<int:pk>/delete/", MemberAnnouncementDeleteView.as_view(), name="member_announcement_delete"),
    path("statement.csv", member_statement_csv, name="member_statement_csv"),
    path("statement.pdf", member_statement_pdf, name="member_statement_pdf"),
    path("license-expired/", MemberLicenseExpiredView.as_view(), name="member_license_expired"),
]