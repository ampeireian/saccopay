from django.urls import path

from analytics.views import (
    AnalyticsDashboard,
    LoanPortfolioData,
    MemberGrowthData,
    SavingsTrendData,
    TopSaversData,
)

urlpatterns = [
    path("", AnalyticsDashboard.as_view(), name="analytics_dashboard"),
    path("data/savings-trend/", SavingsTrendData.as_view(), name="analytics_savings_trend"),
    path("data/loan-portfolio/", LoanPortfolioData.as_view(), name="analytics_loan_portfolio"),
    path("data/member-growth/", MemberGrowthData.as_view(), name="analytics_member_growth"),
    path("data/top-savers/", TopSaversData.as_view(), name="analytics_top_savers"),
]