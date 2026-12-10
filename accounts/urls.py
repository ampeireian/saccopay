"""Authentication URLs."""
from django.urls import path

from accounts.views import (
    LicenseExpiredView,
    LogoutView,
    PasswordChangeView,
    SaccoLoginView,
)

urlpatterns = [
    path("login/", SaccoLoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("password-change/", PasswordChangeView.as_view(), name="password_change"),
    path("license-expired/", LicenseExpiredView.as_view(), name="license_expired"),
]