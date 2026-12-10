"""Base DRF permission classes: role-level gates."""
from __future__ import annotations

from rest_framework.permissions import BasePermission


class IsSuperAdmin(BasePermission):
    """Platform owner. No tenant. Full access."""

    message = "Only the platform owner can access this."

    def has_permission(self, request, view):
        u = getattr(request, "user", None)
        return bool(u and u.is_authenticated and getattr(u, "is_super_admin", False))


class IsSaccoAdmin(BasePermission):
    """Any SACCO_ADMIN (any sub_role). Rejects members and super admins."""

    message = "Only SACCO administrators can access this."

    def has_permission(self, request, view):
        u = getattr(request, "user", None)
        return bool(u and u.is_authenticated and getattr(u, "is_sacco_admin", False))


class IsSaccoAdminAny(BasePermission):
    """
    Any SACCO administrator (Treasurer / Chairperson / Auditor). Same as
    IsSaccoAdmin — kept as a distinct name for view-level readability.
    """

    message = "Only SACCO administrators can access this."

    def has_permission(self, request, view):
        u = getattr(request, "user", None)
        return bool(u and u.is_authenticated and getattr(u, "is_sacco_admin", False))


class IsMember(BasePermission):
    """End-user member. Rejects admins and super admins."""

    message = "Only members can access this."

    def has_permission(self, request, view):
        u = getattr(request, "user", None)
        return bool(u and u.is_authenticated and getattr(u, "is_member", False))


class IsChairperson(BasePermission):
    """Sub-role gate: Chairperson only."""

    message = "Only the Chairperson can do this."

    def has_permission(self, request, view):
        u = getattr(request, "user", None)
        return bool(u and u.is_authenticated and getattr(u, "is_chairperson", False))