"""Audit-log writer. Every state change goes through here."""
from __future__ import annotations

from decimal import Decimal

from saccos.models import AuditLog, SACCO


def log_action(
    *,
    sacco: SACCO,
    actor,
    action: str,
    target_repr: str = "",
    amount: Decimal | None = None,
    notes: str = "",
    ip_address: str | None = None,
) -> AuditLog:
    """
    Append one immutable audit row. Caller is responsible for wrapping the
    business write + this call in a transaction.atomic() block when atomicity
    matters (all financial writes do).
    """
    return AuditLog.objects.create(
        sacco=sacco,
        actor=actor,
        action=action,
        target_repr=target_repr[:200],
        amount=amount,
        notes=notes,
        ip_address=ip_address,
    )


def client_ip(request) -> str | None:
    """Extract client IP safely from a Django request."""
    if request is None:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")