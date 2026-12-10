"""Super Admin URLs — includes per-SACCO member management."""
from django.urls import path

from saccos.views import (
    GlobalAuditLogView,
    GlobalSmsLogView,
    SaccoCreateView,
    SaccoDetailView,
    SaccoExtendView,
    SaccoForceLockView,
    SaccoResetAdminPinView,
    SaccoToggleActiveView,
    SaccoUnlockView,
    SuperAdminDashboard,
    SuperAdminMemberCreateView,
    SuperAdminMemberDetailView,
    SuperAdminMemberListView,
    SuperAdminMemberResetPinView,
)

urlpatterns = [
    path("", SuperAdminDashboard.as_view(), name="superadmin_dashboard"),
    path("new/", SaccoCreateView.as_view(), name="sacco_create"),
    path("saccos/<int:pk>/", SaccoDetailView.as_view(), name="sacco_detail"),
    path("saccos/<int:pk>/extend/", SaccoExtendView.as_view(), name="sacco_extend"),
    path("saccos/<int:pk>/force-lock/", SaccoForceLockView.as_view(), name="sacco_force_lock"),
    path("saccos/<int:pk>/unlock/", SaccoUnlockView.as_view(), name="sacco_unlock"),
    path("saccos/<int:pk>/toggle/", SaccoToggleActiveView.as_view(), name="sacco_toggle"),
    path("saccos/<int:pk>/users/<int:user_id>/reset-pin/", SaccoResetAdminPinView.as_view(), name="sacco_reset_admin_pin"),
    path("sms-log/", GlobalSmsLogView.as_view(), name="superadmin_sms_log"),
    path("audit-log/", GlobalAuditLogView.as_view(), name="superadmin_audit_log"),
    # Per-SACCO member management
    path("saccos/<int:sacco_id>/members/", SuperAdminMemberListView.as_view(), name="superadmin_member_list"),
    path("saccos/<int:sacco_id>/members/new/", SuperAdminMemberCreateView.as_view(), name="superadmin_member_create"),
    path("saccos/<int:sacco_id>/members/<int:pk>/", SuperAdminMemberDetailView.as_view(), name="superadmin_member_detail"),
    path("saccos/<int:sacco_id>/members/<int:pk>/reset-pin/", SuperAdminMemberResetPinView.as_view(), name="superadmin_member_reset_pin"),
]