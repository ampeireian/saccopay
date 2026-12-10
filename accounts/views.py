"""Authentication views + lockout pages."""
from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login as auth_login, logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.db.models import Count, Sum
from accounts.forms import SaccoLoginForm, SetPermanentPinForm
from accounts.models import Role
from saccos.services.audit import client_ip, log_action
from django.db.models import Sum

# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------
@method_decorator(never_cache, name="dispatch")
class SaccoLoginView(View):
    """Three-factor login: SACCO code (optional) + phone + PIN."""

    template_name = "accounts/login.html"

    def get(self, request):
        if request.user.is_authenticated:
            return self._post_login_redirect(request.user)
        initial = {"sacco_code": request.GET.get("sacco_code", "").upper()}
        return render(
            request,
            self.template_name,
            {"form": SaccoLoginForm(request=request, initial=initial)},
        )

    def post(self, request):
        if request.user.is_authenticated:
            return self._post_login_redirect(request.user)

        form = SaccoLoginForm(request=request, data=request.POST)
        if not form.is_valid():
            self._audit_failed_login(request, form)
            return render(request, self.template_name, {"form": form}, status=401)

        user = form.user
        auth_login(request, user)
        user.last_login_ip = client_ip(request)
        user.save(update_fields=["last_login_ip"])

        messages.success(request, f"Welcome, {user.full_name.split()[0]}.")
        return self._post_login_redirect(user)

    def _post_login_redirect(self, user):
        if user.must_change_password:
            return redirect("password_change")
        if user.role == Role.SUPER_ADMIN:
            return redirect("superadmin_dashboard")
        if user.role == Role.SACCO_ADMIN:
            return redirect("sacco_dashboard")
        if user.role == Role.MEMBER:
            return redirect("member_home")
        return redirect("/")

    def _audit_failed_login(self, request, form):
        try:
            sacco = getattr(form, "_sacco", None)
            if not sacco:
                return
            phone = (request.POST.get("phone_number") or "").strip()
            log_action(
                sacco=sacco, actor=None, action="LOGIN_FAILED",
                target_repr=f"phone={phone}",
                notes="Authentication failed.",
                ip_address=client_ip(request),
            )
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------
@method_decorator(never_cache, name="dispatch")
class LogoutView(View):
    def post(self, request):
        auth_logout(request)
        return redirect("login")

    def get(self, request):
        auth_logout(request)
        return redirect("login")


# ---------------------------------------------------------------------------
# Forced / voluntary PIN change
# ---------------------------------------------------------------------------
@method_decorator(login_required, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class PasswordChangeView(View):
    template_name = "accounts/password_change.html"

    def get(self, request):
        return render(
            request, self.template_name,
            {"form": SetPermanentPinForm(user=request.user)},
        )

    def post(self, request):
        form = SetPermanentPinForm(user=request.user, data=request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form}, status=400)

        user = request.user
        user.set_password(form.cleaned_data["new_pin"])
        user.must_change_password = False
        user.failed_pin_attempts = 0
        user.pin_locked_until = None
        user.save(update_fields=[
            "password", "must_change_password",
            "failed_pin_attempts", "pin_locked_until",
        ])

        # User changed their own PIN — they already know it. Send "if this
        # wasn't you, contact support" — NOT the OTP.
        try:
            from sms.services import sms_pin_changed
            sms_pin_changed(user)
        except Exception:
            pass

        messages.success(request, "PIN updated. You can now use the new PIN.")

        if user.role == Role.SUPER_ADMIN:
            return redirect("superadmin_dashboard")
        if user.role == Role.SACCO_ADMIN:
            return redirect("sacco_dashboard")
        return redirect("member_home")


# ---------------------------------------------------------------------------
# Lockout pages
# ---------------------------------------------------------------------------
class LicenseExpiredView(View):
    template_name = "accounts/license_expired.html"

    def get(self, request):
        sacco = getattr(request, "sacco", None) or getattr(request.user, "sacco", None)
        return render(request, self.template_name, {
            "sacco": sacco,
            "platform_phone": settings.SACCOPAY_PLATFORM_PHONE,
        })


class MemberLicenseExpiredView(View):
    template_name = "member/license_expired.html"

    def get(self, request):
        sacco = getattr(request, "sacco", None) or getattr(request.user, "sacco", None)
        return render(request, self.template_name, {
            "sacco": sacco,
            "support_phone": sacco.support_phone if sacco else "",
            "platform_phone": getattr(settings, "SACCOPAY_PLATFORM_PHONE", ""),
        })
    # ---------------------------------------------------------------------------
# Member portal (web, PWA-friendly)
# ---------------------------------------------------------------------------
from django.contrib.auth.decorators import login_required
from django.utils.decorators import method_decorator
from accounts.mixins import MemberRequiredMixin


class MemberHomeView(MemberRequiredMixin, View):
    """Mobile dashboard: savings balance, active loan, latest announcements."""

    template_name = "member/home.html"

    def get(self, request):
        from decimal import Decimal
        from ledger.models import Transaction, member_savings_balance
        from loans.models import Loan
        from saccos.models import Announcement

        member = request.user
        sacco = request.sacco or member.sacco
        balance = member_savings_balance(member)

        active_loan = (
            Loan.objects
            .filter(sacco=sacco, member=member, status=Loan.Status.ACTIVE)
            .order_by("-created_at")
            .first()
        )
        pending_loan = (
            Loan.objects
            .filter(sacco=sacco, member=member, status=Loan.Status.PENDING_APPROVAL)
            .order_by("-created_at")
            .first()
        )

        recent_txns = (
            Transaction.objects
            .filter(sacco=sacco, member=member)
            .order_by("-occurred_on", "-created_at")[:5]
        )
        announcements = (
            Announcement.objects
            .filter(sacco=sacco)
            .order_by("-is_pinned", "-published_at")[:3]
        )

        # This month's deposits
        from django.utils import timezone
        month_start = timezone.localdate().replace(day=1)
        deposits_this_month = (
            Transaction.objects
            .filter(
                sacco=sacco, member=member,
                type__in=[Transaction.Type.SAVINGS_DEPOSIT, Transaction.Type.SHARE_PURCHASE],
                occurred_on__gte=month_start, is_reversal=False,
            )
            .aggregate(t=Sum("amount"))["t"] or Decimal("0")
        )

        return render(request, self.template_name, {
            "sacco": sacco,
            "balance": balance,
            "active_loan": active_loan,
            "pending_loan": pending_loan,
            "recent_txns": recent_txns,
            "announcements": announcements,
            "deposits_this_month": deposits_this_month,
        })


class MemberSavingsView(MemberRequiredMixin, View):
    """Full savings ledger with running balance."""

    template_name = "member/savings.html"

    def get(self, request):
        from decimal import Decimal
        from django.core.paginator import Paginator
        from ledger.models import Transaction, member_savings_balance

        member = request.user
        sacco = request.sacco or member.sacco
        balance = member_savings_balance(member)

        qs = (
            Transaction.objects
            .filter(sacco=sacco, member=member)
            .order_by("-occurred_on", "-created_at")
        )
        paginator = Paginator(qs, 30)
        page = paginator.get_page(request.GET.get("page") or 1)

        # Running balance calculation — build in order of the queryset.
        # For correct running balances, recompute from the first transaction.
        all_txns = list(
            Transaction.objects
            .filter(sacco=sacco, member=member)
            .order_by("occurred_on", "created_at")
        )
        running = Decimal("0.00")
        balance_by_id = {}
        for t in all_txns:
            if t.type in (Transaction.Type.SAVINGS_DEPOSIT, Transaction.Type.SHARE_PURCHASE):
                running += t.amount
            elif t.type == Transaction.Type.WITHDRAWAL:
                running -= t.amount
            elif t.type == Transaction.Type.REVERSAL and t.reversal_of:
                if t.reversal_of.type in (Transaction.Type.SAVINGS_DEPOSIT, Transaction.Type.SHARE_PURCHASE):
                    running -= t.amount
                elif t.reversal_of.type == Transaction.Type.WITHDRAWAL:
                    running += t.amount
            balance_by_id[t.id] = running

        return render(request, self.template_name, {
            "sacco": sacco,
            "balance": balance,
            "page": page,
            "balance_by_id": balance_by_id,
        })


class MemberLoansView(MemberRequiredMixin, View):
    """All of the member's loans with status and progress."""

    template_name = "member/loans.html"

    def get(self, request):
        from decimal import Decimal
        from loans.models import Loan

        member = request.user
        sacco = request.sacco or member.sacco
        loans = (
            Loan.objects
            .filter(sacco=sacco, member=member)
            .exclude(status__in=[Loan.Status.PENDING_APPROVAL, Loan.Status.REJECTED])
            .order_by("-created_at")
        )

        # Attach a simple progress percentage.
        loan_rows = []
        for loan in loans:
            loan_rows.append({
                "loan": loan,
                "progress": loan.repayment_progress_pct,
                "schedule": loan.build_schedule(installments=4) if loan.status == Loan.Status.ACTIVE else [],
            })

        return render(request, self.template_name, {
            "sacco": sacco,
            "loans": loan_rows,
        })


class MemberProfileView(MemberRequiredMixin, View):
    """Profile, PIN change, logout."""

    template_name = "member/profile.html"

    def get(self, request):
        sacco = request.sacco or request.user.sacco
        return render(request, self.template_name, {
            "sacco": sacco,
        })
# ---------------------------------------------------------------------------
# Member analytics + rankings
# ---------------------------------------------------------------------------
class MemberAnalyticsView(MemberRequiredMixin, View):
    """SACCO-wide analytics visible to members. No individual amounts."""

    template_name = "member/analytics.html"

    def get(self, request):
        from ledger.models import Transaction, member_savings_balance
        from loans.models import Loan
        from accounts.models import Role, User

        sacco = request.sacco or request.user.sacco
        members_count = sacco.users.filter(role=Role.MEMBER).count()

        # 12-month savings trend
        from datetime import date, timedelta
        from django.utils import timezone
        today = timezone.localdate()
        twelve_ago = today.replace(day=1) - timedelta(days=365)
        rows = (
            Transaction.objects
            .filter(sacco=sacco, occurred_on__gte=twelve_ago, is_reversal=False)
            .annotate(m=models.functions.TruncMonth("occurred_on"))
            .values("m", "type")
            .annotate(total=Sum("amount"))
        )
        savings_buckets = {}
        for r in rows:
            key = r["m"].strftime("%b %y") if r["m"] else ""
            amount = r["total"] or 0
            if r["type"] in ("SAVINGS_DEPOSIT", "SHARE_PURCHASE"):
                savings_buckets[key] = savings_buckets.get(key, 0) + amount
            elif r["type"] == "WITHDRAWAL":
                savings_buckets[key] = savings_buckets.get(key, 0) - amount

        # Member growth
        growth_rows = (
            User.objects
            .filter(sacco=sacco, role=Role.MEMBER, date_joined__gte=twelve_ago)
            .annotate(m=models.functions.TruncMonth("date_joined"))
            .values("m")
            .annotate(c=Count("id"))
        )
        growth_buckets = {r["m"].strftime("%b %y"): r["c"] for r in growth_rows if r["m"]}

        # Loan portfolio (aggregated, no per-member amounts)
        base = Loan.objects.filter(sacco=sacco)
        portfolio = {
            "active": base.filter(status=Loan.Status.ACTIVE).count(),
            "paid": base.filter(status=Loan.Status.PAID).count(),
            "pending": base.filter(status=Loan.Status.PENDING_APPROVAL).count(),
            "defaulted": base.filter(status=Loan.Status.DEFAULTED).count(),
        }

        # Rankings — name + rank only, no amounts (that's MemberRankingsView)
        return render(request, self.template_name, {
            "sacco": sacco,
            "members_count": members_count,
            "portfolio": portfolio,
            "savings_trend_labels": list(savings_buckets.keys()),
            "savings_trend_data": list(savings_buckets.values()),
            "growth_labels": list(growth_buckets.keys()),
            "growth_data": list(growth_buckets.values()),
        })


class MemberRankingsView(MemberRequiredMixin, View):
    """
    Public leaderboard. Each member sees:
      - their own rank + their own amount
      - every other member's rank + name + badge (no amount)
    """

    template_name = "member/rankings.html"

    def get(self, request):
        from decimal import Decimal
        from accounts.models import Role, User
        from ledger.models import member_savings_balance

        sacco = request.sacco or request.user.sacco

        rows = []
        for m in sacco.users.filter(role=Role.MEMBER):
            rows.append({
                "user": m,
                "balance": member_savings_balance(m),
            })
        rows.sort(key=lambda r: r["balance"], reverse=True)

        # Compute ranks (ties share a rank, then skip).
        ranked = []
        rank = 0
        last_balance = None
        for i, r in enumerate(rows, start=1):
            if r["balance"] != last_balance:
                rank = i
                last_balance = r["balance"]
            ranked.append({
                "user": r["user"],
                "balance": r["balance"],
                "rank": rank,
            })

        # Enrich with badge derived from balance thresholds.
        for r in ranked:
            b = r["balance"]
            if b >= Decimal("500000"):
                r["badge"] = "Platinum"
                r["badge_class"] = "badge-blue"
            elif b >= Decimal("200000"):
                r["badge"] = "Gold"
                r["badge_class"] = "badge-yellow"
            elif b >= Decimal("50000"):
                r["badge"] = "Silver"
                r["badge_class"] = "badge-green"
            else:
                r["badge"] = "Bronze"
                r["badge_class"] = "badge"

        me = request.user
        my_row = next((r for r in ranked if r["user"].id == me.id), None)

        return render(request, self.template_name, {
            "sacco": sacco,
            "rankings": ranked,
            "my_row": my_row,
            "total_members": len(ranked),
        })


# ---------------------------------------------------------------------------
# Member announcements
# ---------------------------------------------------------------------------
class MemberAnnouncementListView(MemberRequiredMixin, View):
    template_name = "member/announcements.html"

    def get(self, request):
        from saccos.models import MemberAnnouncement
        sacco = request.sacco or request.user.sacco
        anns = (
            MemberAnnouncement.objects
            .filter(sacco=sacco)
            .select_related("author")
            .order_by("-is_pinned", "-created_at")
        )
        return render(request, self.template_name, {
            "sacco": sacco,
            "announcements": anns,
        })


class MemberAnnouncementCreateView(MemberRequiredMixin, View):
    template_name = "member/announcement_form.html"

    def get(self, request):
        from saccos.forms import MemberAnnouncementForm
        return render(request, self.template_name, {
            "sacco": request.sacco or request.user.sacco,
            "form": MemberAnnouncementForm(),
        })

    def post(self, request):
        from saccos.forms import MemberAnnouncementForm
        from saccos.models import MemberAnnouncement, AuditLog
        from saccos.services.audit import client_ip, log_action

        form = MemberAnnouncementForm(data=request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {
                "sacco": request.sacco or request.user.sacco,
                "form": form,
            }, status=400)

        cd = form.cleaned_data
        ann = MemberAnnouncement.objects.create(
            sacco=request.sacco or request.user.sacco,
            author=request.user,
            title=cd["title"].strip(),
            body=cd["body"].strip(),
            tag=cd["tag"],
        )
        log_action(
            sacco=ann.sacco, actor=request.user, action="USER_CREATED",
            target_repr=f"MemberAnnouncement #{ann.id}",
            notes=f"tag={ann.tag}",
            ip_address=client_ip(request),
        )
        messages.success(request, "Announcement posted.")
        return redirect("member_announcements")


class MemberAnnouncementDeleteView(MemberRequiredMixin, View):
    def post(self, request, pk):
        from saccos.models import MemberAnnouncement

        ann = get_object_or_404(MemberAnnouncement, pk=pk, sacco=request.sacco or request.user.sacco)
        if ann.author_id != request.user.id:
            messages.error(request, "You can only delete your own announcements.")
            return redirect("member_announcements")
        ann.delete()
        messages.success(request, "Announcement deleted.")
        return redirect("member_announcements")
# ---------------------------------------------------------------------------
# Member statement exports (own data only)
# ---------------------------------------------------------------------------
@login_required
def member_statement_csv(request):
    """Download the member's own savings statement as CSV."""
    import csv
    from django.http import HttpResponse
    from ledger.models import Transaction, member_savings_balance

    if not request.user.is_member:
        return redirect("login")

    sacco = request.sacco or request.user.sacco
    member = request.user

    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = (
        f'attachment; filename="savings-{sacco.sacco_code}-{member.member_number or member.id}.csv"'
    )
    writer = csv.writer(response)
    writer.writerow([f"{sacco.name} — Savings statement for {member.full_name}"])
    writer.writerow([f"Member #: {member.member_number or '—'}  |  Phone: {member.phone_number}"])
    writer.writerow([])
    writer.writerow(["Date", "Type", "Method", "Amount (UGX)", "Reference", "Notes", "Reversal"])

    qs = (
        Transaction.objects
        .filter(sacco=sacco, member=member)
        .order_by("occurred_on", "created_at")
    )
    for t in qs:
        writer.writerow([
            t.occurred_on.isoformat(),
            t.get_type_display(),
            t.get_method_display(),
            f"{t.amount:.2f}",
            t.reference or "",
            t.notes or "",
            "yes" if t.is_reversal else "",
        ])

    writer.writerow([])
    writer.writerow(["", "", "", f"Current balance: {member_savings_balance(member):.2f}"])
    return response


@login_required
def member_statement_pdf(request):
    """Download the member's own savings statement as PDF."""
    from datetime import date
    from decimal import Decimal
    from django.http import HttpResponse
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from ledger.models import Transaction, member_savings_balance

    if not request.user.is_member:
        return redirect("login")

    sacco = request.sacco or request.user.sacco
    member = request.user
    today = date.today()

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = (
        f'attachment; filename="savings-{sacco.sacco_code}-{member.member_number or member.id}.pdf"'
    )

    doc = SimpleDocTemplate(
        response, pagesize=A4,
        leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24,
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"<b>{sacco.name}</b>", styles["Heading2"]),
        Paragraph(f"Savings statement — {member.full_name}", styles["Normal"]),
        Paragraph(
            f"Member #: {member.member_number or '—'} · Phone: {member.phone_number} "
            f"· Generated {today.isoformat()}",
            styles["Normal"],
        ),
        Spacer(1, 12),
    ]

    data = [["Date", "Type", "Method", "Amount (UGX)", "Reference"]]
    qs = (
        Transaction.objects
        .filter(sacco=sacco, member=member)
        .order_by("-occurred_on", "-created_at")[:200]
    )
    for t in qs:
        data.append([
            t.occurred_on.isoformat(),
            t.get_type_display(),
            t.get_method_display(),
            f"{t.amount:.2f}",
            t.reference or "—",
        ])

    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E6F3A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 8),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F9FAFB")]),
        ("ALIGN", (3, 1), (3, -1), "RIGHT"),
    ]))
    story.append(table)
    story.append(Spacer(1, 12))
    story.append(Paragraph(
        f"<b>Current balance: UGX {member_savings_balance(member):,.2f}</b>",
        styles["Normal"],
    ))
    doc.build(story)
    return response