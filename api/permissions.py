"""DRF exception handling: friendly 403s + license lockout."""
from __future__ import annotations

import logging

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from rest_framework.exceptions import PermissionDenied as DRFPermissionDenied
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger("saccopay.api")


def saccopay_exception_handler(exc, context):
    """
    Extend DRF's default handler to:
      * Detect license lockout first and return a JSON 403 with a specific body.
      * Convert Django's PermissionDenied into a 403 with the message.
      * Convert DRF's PermissionDenied into a 403 with the message.
    """
    request = context.get("request") if context else None

    # 1) License lockout — highest priority, do not leak other errors.
    if request is not None:
        user = getattr(request, "user", None)
        if (
            user is not None
            and user.is_authenticated
            and not getattr(user, "is_super_admin", False)
        ):
            sacco = getattr(request, "sacco", None) or getattr(user, "sacco", None)
            if sacco is not None and sacco.is_locked_out:
                return Response(
                    {"detail": "SACCO license expired. Contact your SACCO."},
                    status=403,
                )

    # 2) Django's PermissionDenied (raised by mixins and view-level checks).
    if isinstance(exc, DjangoPermissionDenied):
        msg = str(exc) or "You don't have permission to do that."
        return Response({"detail": msg}, status=403)

    # 3) DRF's PermissionDenied (raised by permission classes).
    if isinstance(exc, DRFPermissionDenied):
        detail = exc.detail if isinstance(exc.detail, str) else exc.detail
        return Response({"detail": detail}, status=403)

    # 4) Default handler.
    return exception_handler(exc, context)