"""Tenant isolation middleware. Runs after AuthenticationMiddleware."""
from __future__ import annotations

import logging

from django.conf import settings
from django.http import Http404

logger = logging.getLogger("saccopay.isolation")


# URL conf prefixes owned by the super admin — never tenant-scoped.
SUPERADMIN_PATH_PREFIXES = ("/superadmin/", "/admin/")


class SaccoIsolationMiddleware:
    """
    Attach `request.sacco` (the current tenant) and enforce cross-tenant
    isolation at the framework level.

    Rules:
      * SUPER_ADMIN → request.sacco is None unless a sacco_id param is present.
        Super admins are trusted to see every SACCO.
      * Authenticated non-super users → request.sacco = user.sacco.
      * URLs that receive a `sacco_id` query-string or body param must match
        request.sacco.id — otherwise 404.
      * Viewsets that resolve a tenant-scoped object must call
        `get_object_or_404(<Model>.objects.filter(sacco=request.sacco), ...)`.
        This middleware is a *safety net*, not a replacement.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # ---------------- attach request.sacco ----------------
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            if getattr(user, "is_super_admin", False):
                request.sacco = None
                request.is_superadmin_path = any(
                    request.path.startswith(p) for p in SUPERADMIN_PATH_PREFIXES
                )
            else:
                sacco = getattr(user, "sacco", None)
                if sacco is None:
                    if settings.DEBUG:
                        logger.warning(
                            "User %s has no SACCO but is not SUPER_ADMIN", user.id
                        )
                    request.sacco = None
                else:
                    request.sacco = sacco
                request.is_superadmin_path = False
        else:
            request.sacco = None
            request.is_superadmin_path = False

        # ---------------- enforce cross-tenant param integrity ----------------
        if request.sacco is not None and not request.is_superadmin_path:
            requested_id = self._resolve_requested_sacco_id(request)
            if requested_id is not None and str(requested_id) != str(request.sacco.id):
                self._reject(request, reason="cross-tenant-param")

        return self.get_response(request)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _resolve_requested_sacco_id(request):
        """
        Return a sacco_id from GET, POST, or JSON body if present.
        Return None if the request does not reference a SACCO explicitly.
        """
        qs = request.GET.get("sacco_id")
        if qs:
            return qs
        if request.method in ("POST", "PUT", "PATCH"):
            body = request.POST.get("sacco_id")
            if body:
                return body
            if request.content_type and "application/json" in request.content_type:
                import json

                try:
                    payload = json.loads(request.body or b"{}")
                    if isinstance(payload, dict) and "sacco_id" in payload:
                        return payload["sacco_id"]
                except Exception:
                    pass
        return None

    @staticmethod
    def _reject(request, reason: str):
        """
        Cross-tenant param detected. Return 404 (not 403) to avoid confirming
        the resource exists.
        """
        raise Http404("Not found.")