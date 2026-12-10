from django.urls import path

from saccos.views import (
    AdminDashboard,
    AnnouncementDeleteView,
    AnnouncementManageView,
    AuditLogListView,
    MemberCreateView,
    MemberDetailView,
    MemberListView,
    MemberResetPinView,
    SendCustomSmsView,
    SmsLogListView,
    health_view,
)

urlpatterns = [
    path("dashboard/", AdminDashboard.as_view(), name="sacco_dashboard"),
    path("health/", health_view, name="sacco_health"),
    path("members/", MemberListView.as_view(), name="member_list"),
    path("members/new/", MemberCreateView.as_view(), name="member_create"),
    path("members/<int:pk>/", MemberDetailView.as_view(), name="member_detail"),
    path("members/<int:pk>/reset-pin/", MemberResetPinView.as_view(), name="member_reset_pin"),
    path("audit-log/", AuditLogListView.as_view(), name="audit_log"),
    path("sms-log/", SmsLogListView.as_view(), name="sms_log"),
    path("sms/send/", SendCustomSmsView.as_view(), name="send_custom_sms"),
    path("announcements/", AnnouncementManageView.as_view(), name="announcement_manage"),
    path("announcements/<int:pk>/delete/", AnnouncementDeleteView.as_view(), name="announcement_delete"),
]