"""License enforcement middleware. Runs after SaccoIsolationMiddleware."""
from __future__ import annotations

import logging

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect

logger = logging.getLogger("saccopay.license")


# Exact paths and prefixes that must never be blocked (per spec Section 4).
EXEMPT_EXACT = {
    "/accounts/login/",
    "/accounts/logout/",
    "/accounts/license-expired/",
    "/accounts/password-change/",
    "/me/license-expired/",
    "/api/v1/login/",
    "/api/v1/token/refresh/",
    "/api/v1/health/",
}

EXEMPT_PREFIXES = (
    "/admin/",
    "/static/",
    "/media/",
    "/superadmin/",
)


def _user_from_jwt(request):
    """
    If the request carries a Bearer JWT, decode it and return the associated
    User (or None). This lets the middleware enforce the lockout before the
    DRF view gets a chance to run JWTAuthentication.
    """
    auth = request.META.get("HTTP_AUTHORIZATION", "")
    if not auth.lower().startswith("bearer "):
        return None
    token = auth[7:].strip()
    if not token:
        return None
    try:
        from rest_framework_simplejwt.tokens import AccessToken
        from accounts.models import User

        access = AccessToken(token)  # validates signature + expiry
        user_id = access.get("user_id")
        if not user_id:
            return None
        return User.objects.select_related("sacco").filter(id=user_id).first()
    except Exception:
        # Invalid/expired token — let DRF handle it (will return 401).
        return None


class LicenseLockoutMiddleware:
    """
    Blocks locked-SACCO users except on exempt paths.

    Handles two auth modes:
      1. Session auth (web)  — request.user is already populated.
      2. JWT auth (API)      — request.user is AnonymousUser; decode the token
                               manually to find the associated SACCO.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Skip entirely on exempt paths — no user lookup, no JWT decode.
        if self._is_exempt_path(request.path):
            return self.get_response(request)

        # Resolve the current user — session first, JWT fallback.
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            effective_user = user
        else:
            effective_user = _user_from_jwt(request)

        # Anonymous or unauthenticated → let the view decide (redirect or 401).
        if effective_user is None or not getattr(effective_user, "is_authenticated", False):
            return self.get_response(request)

        # Super admins are never blocked.
        if getattr(effective_user, "is_super_admin", False):
            return self.get_response(request)

        # Find the SACCO (session may have set request.sacco already).
        sacco = (
            getattr(request, "sacco", None)
            or getattr(effective_user, "sacco", None)
        )
        if sacco is None:
            return self.get_response(request)

        # ---- Not locked: pass through, add grace header if applicable. ----
        if not sacco.is_locked_out:
            response = self.get_response(request)
            if sacco.is_in_grace_period:
                response["X-SaccoPay-Grace-Days"] = str(sacco.days_until_lockout)
            return response

        # ---- LOCKED ----
        logger.info(
            "License lockout: user=%s sacco=%s path=%s",
            effective_user.id, sacco.id, request.path,
        )

        # API → JSON 403
        if request.path.startswith("/api/"):
            return JsonResponse(
                {"detail": "SACCO license expired. Contact your SACCO."},
                status=403,
            )

        # Member → member lockout page
        if getattr(effective_user, "is_member", False):
            return redirect("member_license_expired")

        # SACCO_ADMIN (any sub_role) → admin lockout page
        return redirect("license_expired")

    @staticmethod
    def _is_exempt_path(path: str) -> bool:
        if path in EXEMPT_EXACT:
            return True
        return any(path.startswith(p) for p in EXEMPT_PREFIXES)