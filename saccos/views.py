"""SACCO views: super-admin portal, admin portal, member management."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from accounts.mixins import (
    CanManageAnnouncementsMixin,
    CanManageMembersMixin,
    CanResetMemberPinMixin,
    SaccoAdminAnyMixin,
    SuperAdminRequiredMixin,
)
from accounts.models import Role, User
from saccos.forms import (
    AnnouncementForm,
    ExtendSubscriptionForm,
    ForceLockForm,
    MemberCreateForm,
    SaccoCreateForm,
    SendCustomSmsForm,
)
from saccos.models import Announcement, SACCO, SmsLog, TempPinDisplay
from saccos.services.audit import client_ip, log_action
from saccos.services.license import extend_subscription, force_lock, unlock
from saccos.services.sacco import (
    create_sacco_with_admin,
    generate_temp_pin,
    next_member_number,
)
from sms.services import send_sms


# =========================================================================
# Health + 403 — MUST stay here; config/urls.py imports them.
# =========================================================================
def health_view(request):
    """Lightweight health probe for Render/Uptime checks — no DB, no auth."""
    return JsonResponse({"status": "ok", "service": "saccopay"})


def permission_denied_view(request, exception=None):
    """
    Custom 403 handler. Surfaces the mixin's reason (e.g. 'Your role
    (Auditor) does not allow recording savings. Ask your Treasurer.')
    into the template.
    """
    reason = ""
    if exception is not None:
        try:
            reason = str(exception.args[0]) if exception.args else str(exception)
        except Exception:
            reason = ""

    if request.path.startswith("/api/"):
        return JsonResponse(
            {"detail": reason or "You don't have permission to do that."},
            status=403,
        )
    return render(request, "errors/403.html", {"reason": reason}, status=403)


# =========================================================================
# Super Admin dashboard
# =========================================================================
class SuperAdminDashboard(SuperAdminRequiredMixin, View):
    template_name = "superadmin/dashboard.html"

    def get(self, request):
        saccos = SACCO.objects.all().order_by("name")
        counts = {
            "total": saccos.count(),
            "active": sum(1 for s in saccos if s.license_status == "ACTIVE"),
            "grace": sum(1 for s in saccos if s.license_status == "GRACE"),
            "locked": sum(1 for s in saccos if s.license_status in ("LOCKED", "FORCED_LOCK")),
        }
        recent_sms = SmsLog.objects.order_by("-created_at")[:10]
        return render(request, self.template_name, {
            "saccos": saccos,
            "counts": counts,
            "recent_sms": recent_sms,
            "today": timezone.localdate(),
        })


# =========================================================================
# SACCO create
# =========================================================================
class SaccoCreateView(SuperAdminRequiredMixin, View):
    template_name = "saccos/sacco_form.html"

    def get(self, request):
        initial = {
            "subscription_expiry": date.today().replace(year=date.today().year + 1),
        }
        return render(request, self.template_name, {"form": SaccoCreateForm(initial=initial)})

    @transaction.atomic
    def post(self, request):
        form = SaccoCreateForm(data=request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=400)

        cd = form.cleaned_data
        result = create_sacco_with_admin(
            name=cd["name"],
            district=cd["district"],
            support_phone=cd["support_phone"],
            subscription_expiry=cd["subscription_expiry"],
            chairperson_name=cd["chairperson_name"],
            chairperson_phone=cd["chairperson_phone"],
            treasurer_name=cd.get("treasurer_name") or None,
            treasurer_phone=cd.get("treasurer_phone") or None,
            tagline=cd.get("tagline") or "",
            actor=request.user,
            request=request,
        )

        from sms.services import sms_otp_issued
        for admin, pin in (
            (result.chairperson, result.chairperson_temp_pin),
            (result.treasurer, result.treasurer_temp_pin),
        ):
            if admin and pin:
                send_sms(
                    sacco=result.sacco,
                    phone=admin.phone_number,
                    template_name="MEMBER_TEMP_PIN",
                    context={
                        "sacco_name": result.sacco.name,
                        "sacco_code": result.sacco.sacco_code,
                        "temp_pin": pin,
                        "platform_url": "app.saccopay.ug",
                    },
                )
                sms_otp_issued(admin, pin, reason="new")

        request.session["new_sacco_pins"] = {
            "sacco_id": result.sacco.id,
            "sacco_code": result.sacco.sacco_code,
            "chair": {
                "name": result.chairperson.full_name,
                "phone": result.chairperson.phone_number,
                "pin": result.chairperson_temp_pin,
            },
            "treasurer": (
                {
                    "name": result.treasurer.full_name,
                    "phone": result.treasurer.phone_number,
                    "pin": result.treasurer_temp_pin,
                }
                if result.treasurer else None
            ),
        }
        return redirect("sacco_detail", pk=result.sacco.id)


# =========================================================================
# SACCO detail
# =========================================================================
class SaccoDetailView(SuperAdminRequiredMixin, View):
    template_name = "saccos/sacco_detail.html"

    def get(self, request, pk):
        sacco = get_object_or_404(SACCO, pk=pk)
        admins = sacco.users.filter(role=Role.SACCO_ADMIN).order_by("sub_role", "full_name")
        members_count = sacco.users.filter(role=Role.MEMBER).count()
        sms_logs = sacco.sms_logs.order_by("-created_at")[:20]

        pins = request.session.pop("new_sacco_pins", None)
        if pins and pins.get("sacco_id") != sacco.id:
            pins = None

        return render(request, self.template_name, {
            "sacco": sacco,
            "admins": admins,
            "members_count": members_count,
            "recent_sms": sms_logs,
            "extend_form": ExtendSubscriptionForm(initial={
                "new_expiry": max(date.today(), sacco.subscription_expiry) + timedelta(days=365),
            }),
            "force_lock_form": ForceLockForm(),
            "new_pins": pins,
        })


class SaccoExtendView(SuperAdminRequiredMixin, View):
    def post(self, request, pk):
        sacco = get_object_or_404(SACCO, pk=pk)
        form = ExtendSubscriptionForm(data=request.POST)
        if not form.is_valid():
            messages.error(request, "Invalid expiry date.")
            return redirect("sacco_detail", pk=pk)
        try:
            extend_subscription(
                sacco=sacco,
                new_expiry=form.cleaned_data["new_expiry"],
                actor=request.user,
                request=request,
            )
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("sacco_detail", pk=pk)

        admin = sacco.users.filter(role=Role.SACCO_ADMIN).first()
        send_sms(
            sacco=sacco,
            phone=admin.phone_number if admin else sacco.support_phone,
            template_name="LICENSE_RENEWED",
            context={"new_expiry": sacco.subscription_expiry.isoformat()},
        )
        messages.success(request, f"License extended to {sacco.subscription_expiry:%d %b %Y}.")
        return redirect("sacco_detail", pk=pk)


class SaccoForceLockView(SuperAdminRequiredMixin, View):
    def post(self, request, pk):
        sacco = get_object_or_404(SACCO, pk=pk)
        form = ForceLockForm(data=request.POST)
        reason = form.cleaned_data.get("reason") if form.is_valid() else ""
        force_lock(sacco=sacco, actor=request.user, reason=reason or "", request=request)
        send_sms(
            sacco=sacco,
            phone=sacco.support_phone,
            template_name="LICENSE_LOCKED",
            context={
                "sacco_name": sacco.name,
                "platform_phone": settings.SACCOPAY_PLATFORM_PHONE,
            },
        )
        messages.success(request, "SACCO locked immediately.")
        return redirect("sacco_detail", pk=pk)


class SaccoUnlockView(SuperAdminRequiredMixin, View):
    def post(self, request, pk):
        sacco = get_object_or_404(SACCO, pk=pk)
        try:
            unlock(sacco=sacco, actor=request.user, request=request)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect("sacco_detail", pk=pk)
        messages.success(request, "SACCO unlocked.")
        return redirect("sacco_detail", pk=pk)


class SaccoToggleActiveView(SuperAdminRequiredMixin, View):
    def post(self, request, pk):
        sacco = get_object_or_404(SACCO, pk=pk)
        sacco.is_active = not sacco.is_active
        sacco.save(update_fields=["is_active", "updated_at"])
        messages.success(
            request, f"SACCO {'activated' if sacco.is_active else 'deactivated'}."
        )
        return redirect("sacco_detail", pk=pk)


class SaccoResetAdminPinView(SuperAdminRequiredMixin, View):
    def post(self, request, pk, user_id):
        sacco = get_object_or_404(SACCO, pk=pk)
        user = get_object_or_404(User, pk=user_id, sacco=sacco)
        if user.role != Role.SACCO_ADMIN:
            messages.error(request, "Only SACCO administrators can have their PIN reset here.")
            return redirect("sacco_detail", pk=pk)

        new_pin = generate_temp_pin()
        user.set_password(new_pin)
        user.must_change_password = True
        user.failed_pin_attempts = 0
        user.pin_locked_until = None
        user.save(update_fields=[
            "password", "must_change_password",
            "failed_pin_attempts", "pin_locked_until",
        ])

        TempPinDisplay.objects.create(user=user, sacco=sacco, pin_plaintext=new_pin)
        log_action(
            sacco=sacco, actor=request.user, action="PIN_RESET",
            target_repr=f"{user.full_name} ({user.phone_number}) [super-admin]",
            notes="Super-admin reset", ip_address=client_ip(request),
        )
        send_sms(
            sacco=sacco, phone=user.phone_number,
            template_name="MEMBER_TEMP_PIN",
            context={
                "sacco_name": sacco.name,
                "sacco_code": sacco.sacco_code,
                "temp_pin": new_pin,
                "platform_url": "app.saccopay.ug",
            },
        )
        from sms.services import sms_otp_issued
        sms_otp_issued(user, new_pin, reason="reset")

        request.session["new_sacco_pins"] = {
            "sacco_id": sacco.id,
            "sacco_code": sacco.sacco_code,
            "chair": None,
            "treasurer": None,
            "reset": {
                "name": user.full_name,
                "phone": user.phone_number,
                "pin": new_pin,
            },
        }
        messages.success(request, f"New temp PIN generated for {user.full_name}.")
        return redirect("sacco_detail", pk=pk)


class GlobalSmsLogView(SuperAdminRequiredMixin, View):
    template_name = "saccos/sms_log.html"

    def get(self, request):
        qs = SmsLog.objects.select_related("sacco").order_by("-created_at")
        if s := request.GET.get("status"):
            qs = qs.filter(status=s)
        if t := request.GET.get("template"):
            qs = qs.filter(template_name=t)
        return render(request, self.template_name, {"logs": qs[:200], "is_super": True})


class GlobalAuditLogView(SuperAdminRequiredMixin, View):
    template_name = "saccos/audit_log.html"

    def get(self, request):
        from saccos.models import AuditLog
        logs = AuditLog.objects.select_related("sacco", "actor").order_by("-created_at")[:200]
        return render(request, self.template_name, {"logs": logs, "is_super": True})


# =========================================================================
# SACCO Admin Dashboard
# =========================================================================
class AdminDashboard(SaccoAdminAnyMixin, View):
    template_name = "saccos/dashboard.html"

    def get(self, request):
        from ledger.models import Transaction
        from loans.models import Loan

        sacco = request.sacco
        members_count = sacco.users.filter(role=Role.MEMBER).count()

        dep = Transaction.objects.filter(
            sacco=sacco,
            type__in=[Transaction.Type.SAVINGS_DEPOSIT, Transaction.Type.SHARE_PURCHASE],
            is_reversal=False,
        ).aggregate(t=Sum("amount"))["t"] or Decimal("0")
        wd = Transaction.objects.filter(
            sacco=sacco, type=Transaction.Type.WITHDRAWAL, is_reversal=False,
        ).aggregate(t=Sum("amount"))["t"] or Decimal("0")
        rev = Transaction.objects.filter(
            sacco=sacco, is_reversal=True,
        ).aggregate(t=Sum("amount"))["t"] or Decimal("0")
        total_savings = dep - wd - rev

        active_loans = Loan.objects.filter(sacco=sacco, status=Loan.Status.ACTIVE)
        total_loans_out = sum((l.outstanding_balance for l in active_loans), Decimal("0"))
        pending_loans = Loan.objects.filter(
            sacco=sacco, status=Loan.Status.PENDING_APPROVAL
        ).count()

        return render(request, self.template_name, {
            "members_count": members_count,
            "total_savings": total_savings,
            "total_loans_out": total_loans_out,
            "pending_loans": pending_loans,
            "recent_txns": Transaction.objects.filter(sacco=sacco).order_by("-created_at")[:5],
            "recent_loans": Loan.objects.filter(sacco=sacco).order_by("-created_at")[:5],
            "recent_announcements": Announcement.objects.filter(sacco=sacco).order_by("-published_at")[:3],
        })


# =========================================================================
# Members
# =========================================================================
class MemberListView(SaccoAdminAnyMixin, View):
    template_name = "saccos/member_list.html"

    def get(self, request):
        from ledger.models import member_savings_balance
        q = (request.GET.get("q") or "").strip()
        qs = request.sacco.users.filter(role=Role.MEMBER).order_by("full_name")
        if q:
            qs = qs.filter(
                Q(full_name__icontains=q)
                | Q(phone_number__icontains=q)
                | Q(member_number__icontains=q)
            )
        paginator = Paginator(qs, 25)
        page = paginator.get_page(request.GET.get("page") or 1)
        members = [{"obj": m, "balance": member_savings_balance(m)} for m in page.object_list]
        return render(request, self.template_name, {"page": page, "members": members, "query": q})


class MemberCreateView(CanManageMembersMixin, View):
    template_name = "saccos/member_form.html"

    def get(self, request):
        return render(request, self.template_name, {"form": MemberCreateForm(sacco=request.sacco)})

    def post(self, request):
        form = MemberCreateForm(sacco=request.sacco, data=request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=400)

        cd = form.cleaned_data
        member_number = (cd.get("member_number") or "").strip() or next_member_number(request.sacco)
        temp_pin = generate_temp_pin()

        user = User.objects.create_user(
            phone_number=cd["phone_number"],
            password=temp_pin,
            full_name=cd["full_name"].strip(),
            role=Role.MEMBER,
            sacco=request.sacco,
            member_number=member_number,
            national_id=(cd.get("national_id") or "").strip(),
            must_change_password=True,
        )
        TempPinDisplay.objects.create(user=user, sacco=request.sacco, pin_plaintext=temp_pin)
        log_action(
            sacco=request.sacco, actor=request.user, action="USER_CREATED",
            target_repr=f"{user.full_name} ({user.phone_number})",
            notes=f"member_number={member_number}",
            ip_address=client_ip(request),
        )
        send_sms(
            sacco=request.sacco, phone=user.phone_number,
            template_name="MEMBER_TEMP_PIN",
            context={
                "sacco_name": request.sacco.name,
                "sacco_code": request.sacco.sacco_code,
                "temp_pin": temp_pin,
                "platform_url": "app.saccopay.ug",
            },
        )
        from sms.services import sms_otp_issued
        sms_otp_issued(user, temp_pin, reason="new")

        request.session["new_member_pin"] = {
            "member_id": user.id,
            "name": user.full_name,
            "phone": user.phone_number,
            "member_number": member_number,
            "pin": temp_pin,
        }
        messages.success(request, f"Member {user.full_name} created.")
        return redirect("member_detail", pk=user.id)


class MemberDetailView(SaccoAdminAnyMixin, View):
    template_name = "saccos/member_detail.html"

    def get(self, request, pk):
        from ledger.models import Transaction, member_savings_balance
        from loans.models import Loan

        member = get_object_or_404(User, pk=pk, sacco=request.sacco, role=Role.MEMBER)
        balance = member_savings_balance(member)
        txns = Transaction.objects.filter(sacco=request.sacco, member=member).order_by("-created_at")[:25]
        loans = Loan.objects.filter(sacco=request.sacco, member=member).order_by("-created_at")

        pins = request.session.pop("new_member_pin", None)
        if pins and pins.get("member_id") != member.id:
            pins = None

        return render(request, self.template_name, {
            "member": member,
            "balance": balance,
            "txns": txns,
            "loans": loans,
            "new_pin": pins,
        })


class MemberResetPinView(CanResetMemberPinMixin, View):
    def post(self, request, pk):
        member = get_object_or_404(User, pk=pk, sacco=request.sacco, role=Role.MEMBER)
        new_pin = generate_temp_pin()
        member.set_password(new_pin)
        member.must_change_password = True
        member.failed_pin_attempts = 0
        member.pin_locked_until = None
        member.save(update_fields=[
            "password", "must_change_password",
            "failed_pin_attempts", "pin_locked_until",
        ])

        TempPinDisplay.objects.create(user=member, sacco=request.sacco, pin_plaintext=new_pin)
        log_action(
            sacco=request.sacco, actor=request.user, action="PIN_RESET",
            target_repr=f"{member.full_name} ({member.phone_number})",
            notes="Treasurer reset", ip_address=client_ip(request),
        )
        send_sms(
            sacco=request.sacco, phone=member.phone_number,
            template_name="MEMBER_TEMP_PIN",
            context={
                "sacco_name": request.sacco.name,
                "sacco_code": request.sacco.sacco_code,
                "temp_pin": new_pin,
                "platform_url": "app.saccopay.ug",
            },
        )
        from sms.services import sms_otp_issued
        sms_otp_issued(member, new_pin, reason="reset")

        request.session["new_member_pin"] = {
            "member_id": member.id,
            "name": member.full_name,
            "phone": member.phone_number,
            "member_number": member.member_number,
            "pin": new_pin,
        }
        messages.success(request, f"New PIN generated for {member.full_name}.")
        return redirect("member_detail", pk=member.pk)


# =========================================================================
# Audit / SMS logs (per SACCO)
# =========================================================================
class AuditLogListView(SaccoAdminAnyMixin, View):
    template_name = "saccos/audit_log.html"

    def get(self, request):
        from saccos.models import AuditLog
        logs = (
            AuditLog.objects
            .filter(sacco=request.sacco)
            .select_related("actor")
            .order_by("-created_at")[:200]
        )
        return render(request, self.template_name, {"logs": logs, "is_super": False})


class SmsLogListView(SaccoAdminAnyMixin, View):
    template_name = "saccos/sms_log.html"

    def get(self, request):
        qs = SmsLog.objects.filter(sacco=request.sacco).order_by("-created_at")
        if s := request.GET.get("status"):
            qs = qs.filter(status=s)
        if t := request.GET.get("template"):
            qs = qs.filter(template_name=t)
        return render(request, self.template_name, {"logs": qs[:200], "is_super": False})


# =========================================================================
# Announcements (admin-published)
# =========================================================================
class AnnouncementManageView(CanManageAnnouncementsMixin, View):
    template_name = "saccos/announcement_manage.html"

    def get(self, request):
        anns = Announcement.objects.filter(sacco=request.sacco).order_by("-is_pinned", "-published_at")
        return render(request, self.template_name, {"announcements": anns, "form": AnnouncementForm()})

    def post(self, request):
        form = AnnouncementForm(data=request.POST)
        if not form.is_valid():
            anns = Announcement.objects.filter(sacco=request.sacco).order_by("-is_pinned", "-published_at")
            return render(request, self.template_name, {"announcements": anns, "form": form}, status=400)

        cd = form.cleaned_data
        Announcement.objects.create(
            sacco=request.sacco,
            title=cd["title"].strip(),
            body=cd["body"].strip(),
            is_pinned=cd.get("is_pinned", False),
            created_by=request.user,
        )
        messages.success(request, "Announcement published.")
        return redirect("announcement_manage")


class AnnouncementDeleteView(CanManageAnnouncementsMixin, View):
    def post(self, request, pk):
        ann = get_object_or_404(Announcement, pk=pk, sacco=request.sacco)
        ann.delete()
        messages.success(request, "Announcement removed.")
        return redirect("announcement_manage")


# =========================================================================
# Custom SMS
# =========================================================================
class SendCustomSmsView(SaccoAdminAnyMixin, View):
    template_name = "saccos/send_sms.html"

    def dispatch(self, request, *args, **kwargs):
        from accounts.permissions.matrix import friendly_permission_error, has_permission_for
        from django.core.exceptions import PermissionDenied

        if (
            request.user.is_authenticated
            and not has_permission_for(request.user.sub_role, "manage_announcements")
        ):
            raise PermissionDenied(
                friendly_permission_error(request.user.sub_role, "manage_announcements")
            )
        return super().dispatch(request, *args, **kwargs)

    def _recent(self, request):
        return (
            SmsLog.objects
            .filter(sacco=request.sacco, template_name="ADMIN_CUSTOM_MESSAGE")
            .order_by("-created_at")[:20]
        )

    def get(self, request):
        return render(request, self.template_name, {
            "form": SendCustomSmsForm(sacco=request.sacco),
            "recent": self._recent(request),
            "results": None,
        })

    def post(self, request):
        from sms.services import send_custom_batch

        form = SendCustomSmsForm(sacco=request.sacco, data=request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {
                "form": form,
                "recent": self._recent(request),
                "results": None,
            }, status=400)

        cd = form.cleaned_data
        body = cd["body"]
        recipient = cd["recipient"]

        if recipient == "":
            recipients = list(request.sacco.users.filter(role=Role.MEMBER))
        else:
            recipients = list(
                request.sacco.users.filter(pk=int(recipient), role=Role.MEMBER)
            )

        if not recipients:
            messages.error(request, "No recipients matched.")
            return redirect("send_custom_sms")

        results = send_custom_batch(request.sacco, recipients, body)

        sent = sum(1 for _, log in results if log and log.status == SmsLog.Status.SENT)
        failed = sum(1 for _, log in results if log and log.status == SmsLog.Status.FAILED)
        skipped = sum(1 for _, log in results if log and log.status == SmsLog.Status.SKIPPED)

        log_action(
            sacco=request.sacco, actor=request.user, action="SMS_CUSTOM_SENT",
            target_repr=f"recipients={len(recipients)} sent={sent} failed={failed} skipped={skipped}",
            notes=body[:200], ip_address=client_ip(request),
        )

        if sent:
            messages.success(
                request,
                f"{sent} SMS sent to AT successfully"
                + (f", {failed} failed" if failed else "")
                + (f", {skipped} skipped (rate limit)" if skipped else "")
                + ".",
            )
        elif failed:
            messages.error(request, f"All {failed} sends failed — see the table below.")
        elif skipped:
            messages.warning(
                request,
                f"All {skipped} sends were skipped by the daily rate limit "
                f"({getattr(settings, 'SMS_DAILY_LIMIT_PER_PHONE', 3)}/phone/day).",
            )

        form = SendCustomSmsForm(sacco=request.sacco, initial={"body": body})
        return render(request, self.template_name, {
            "form": form,
            "recent": self._recent(request),
            "results": results,
        })


# =========================================================================
# Super Admin member management (per-SACCO)
# =========================================================================
class _SuperAdminTargetSaccoMixin(LoginRequiredMixin):
    """Resolve <sacco_id> into self.sacco; enforce Super Admin."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not getattr(request.user, "is_super_admin", False):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied("Only the platform owner can access this.")

        self.sacco = get_object_or_404(SACCO, pk=kwargs["sacco_id"])
        request.target_sacco = self.sacco
        return super().dispatch(request, *args, **kwargs)


class SuperAdminMemberListView(_SuperAdminTargetSaccoMixin, View):
    template_name = "superadmin/member_list.html"

    def get(self, request, sacco_id):
        from ledger.models import member_savings_balance

        q = (request.GET.get("q") or "").strip()
        qs = self.sacco.users.filter(role=Role.MEMBER).order_by("full_name")
        if q:
            qs = qs.filter(
                Q(full_name__icontains=q)
                | Q(phone_number__icontains=q)
                | Q(member_number__icontains=q)
            )
        paginator = Paginator(qs, 25)
        page = paginator.get_page(request.GET.get("page") or 1)
        members = [{"obj": m, "balance": member_savings_balance(m)} for m in page.object_list]
        return render(request, self.template_name, {
            "sacco": self.sacco, "page": page, "members": members, "query": q,
        })


class SuperAdminMemberCreateView(_SuperAdminTargetSaccoMixin, View):
    template_name = "superadmin/member_form.html"

    def get(self, request, sacco_id):
        return render(request, self.template_name, {
            "sacco": self.sacco,
            "form": MemberCreateForm(sacco=self.sacco),
        })

    def post(self, request, sacco_id):
        form = MemberCreateForm(sacco=self.sacco, data=request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {
                "sacco": self.sacco, "form": form,
            }, status=400)

        cd = form.cleaned_data
        member_number = (cd.get("member_number") or "").strip() or next_member_number(self.sacco)
        temp_pin = generate_temp_pin()

        user = User.objects.create_user(
            phone_number=cd["phone_number"],
            password=temp_pin,
            full_name=cd["full_name"].strip(),
            role=Role.MEMBER,
            sacco=self.sacco,
            member_number=member_number,
            national_id=(cd.get("national_id") or "").strip(),
            must_change_password=True,
        )
        TempPinDisplay.objects.create(user=user, sacco=self.sacco, pin_plaintext=temp_pin)
        log_action(
            sacco=self.sacco, actor=request.user, action="USER_CREATED",
            target_repr=f"{user.full_name} ({user.phone_number}) [super-admin]",
            notes=f"member_number={member_number}",
            ip_address=client_ip(request),
        )
        send_sms(
            sacco=self.sacco, phone=user.phone_number,
            template_name="MEMBER_TEMP_PIN",
            context={
                "sacco_name": self.sacco.name,
                "sacco_code": self.sacco.sacco_code,
                "temp_pin": temp_pin,
                "platform_url": "app.saccopay.ug",
            },
        )
        from sms.services import sms_otp_issued
        sms_otp_issued(user, temp_pin, reason="new")

        request.session["new_member_pin"] = {
            "member_id": user.id,
            "name": user.full_name,
            "phone": user.phone_number,
            "member_number": member_number,
            "pin": temp_pin,
        }
        messages.success(request, f"Member {user.full_name} created.")
        return redirect("superadmin_member_detail", sacco_id=self.sacco.id, pk=user.id)


class SuperAdminMemberDetailView(_SuperAdminTargetSaccoMixin, View):
    template_name = "superadmin/member_detail.html"

    def get(self, request, sacco_id, pk):
        from ledger.models import Transaction, member_savings_balance
        from loans.models import Loan

        member = get_object_or_404(User, pk=pk, sacco=self.sacco, role=Role.MEMBER)
        balance = member_savings_balance(member)
        txns = Transaction.objects.filter(
            sacco=self.sacco, member=member,
        ).order_by("-created_at")[:25]
        loans = Loan.objects.filter(
            sacco=self.sacco, member=member,
        ).order_by("-created_at")

        pins = request.session.pop("new_member_pin", None)
        if pins and pins.get("member_id") != member.id:
            pins = None

        return render(request, self.template_name, {
            "sacco": self.sacco,
            "member": member,
            "balance": balance,
            "txns": txns,
            "loans": loans,
            "new_pin": pins,
        })


class SuperAdminMemberResetPinView(_SuperAdminTargetSaccoMixin, View):
    def post(self, request, sacco_id, pk):
        member = get_object_or_404(User, pk=pk, sacco=self.sacco, role=Role.MEMBER)
        new_pin = generate_temp_pin()
        member.set_password(new_pin)
        member.must_change_password = True
        member.failed_pin_attempts = 0
        member.pin_locked_until = None
        member.save(update_fields=[
            "password", "must_change_password",
            "failed_pin_attempts", "pin_locked_until",
        ])
        TempPinDisplay.objects.create(user=member, sacco=self.sacco, pin_plaintext=new_pin)
        log_action(
            sacco=self.sacco, actor=request.user, action="PIN_RESET",
            target_repr=f"{member.full_name} ({member.phone_number}) [super-admin]",
            notes="Super-admin reset", ip_address=client_ip(request),
        )
        send_sms(
            sacco=self.sacco, phone=member.phone_number,
            template_name="MEMBER_TEMP_PIN",
            context={
                "sacco_name": self.sacco.name,
                "sacco_code": self.sacco.sacco_code,
                "temp_pin": new_pin,
                "platform_url": "app.saccopay.ug",
            },
        )
        from sms.services import sms_otp_issued
        sms_otp_issued(member, new_pin, reason="reset")

        request.session["new_member_pin"] = {
            "member_id": member.id,
            "name": member.full_name,
            "phone": member.phone_number,
            "member_number": member.member_number,
            "pin": new_pin,
        }
        messages.success(request, f"New PIN generated for {member.full_name}.")
        return redirect("superadmin_member_detail", sacco_id=self.sacco.id, pk=member.pk)