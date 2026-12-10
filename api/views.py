"""DRF API views for the SaccoPay mobile app."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.http import JsonResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import Role
from ledger.models import Transaction, member_savings_balance
from loans.models import Loan
from saccos.models import Announcement, MemberAnnouncement

from .serializers import (
    AnnouncementSerializer,
    DashboardSummarySerializer,
    LoanPortfolioSerializer,
    LoanSerializer,
    LoginSerializer,
    MemberAnnouncementSerializer,
    MemberGrowthSerializer,
    MemberProfileSerializer,
    RankingsSerializer,
    SavingsTrendSerializer,
    SetNewPinSerializer,
    TopSaversSerializer,
    TransactionSerializer,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# Helper — JWT claims
# ---------------------------------------------------------------------------
def _jwt_payload(user) -> dict:
    """Custom claims embedded in the access token."""
    return {
        "user_id": user.id,
        "sacco_code": user.sacco.sacco_code if user.sacco else "",
        "role": user.role,
        "sub_role": user.sub_role or "",
        "member_number": user.member_number or "",
        "phone_number": user.phone_number,
    }


def _issue_tokens(user) -> dict:
    refresh = RefreshToken.for_user(user)
    for key, value in _jwt_payload(user).items():
        refresh[key] = value
    return {
        "access": str(refresh.access_token),
        "refresh": str(refresh),
    }


# ---------------------------------------------------------------------------
# Health (public)
# ---------------------------------------------------------------------------
def health_api(request):
    return JsonResponse({"status": "ok", "service": "saccopay", "api": "v1"})


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
class LoginView(APIView):
    """
    POST /api/v1/login/
    Body: {sacco_code, phone_number, pin}
    Returns: {access, refresh, user, must_change_password}
    """

    permission_classes = [AllowAny]
    throttle_scope = "login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]

        # Record last-login IP.
        xff = request.META.get("HTTP_X_FORWARDED_FOR")
        user.last_login_ip = (
            xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR")
        )
        user.save(update_fields=["last_login_ip"])

        tokens = _issue_tokens(user)
        return Response({
            **tokens,
            "user": MemberProfileSerializer(user).data,
            "must_change_password": user.must_change_password,
        })


class SetNewPinView(APIView):
    """POST /api/v1/me/set-pin/  — change current PIN (also used for forced change)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = SetNewPinSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        user = request.user
        user.set_password(serializer.validated_data["new_pin"])
        user.must_change_password = False
        user.failed_pin_attempts = 0
        user.pin_locked_until = None
        user.save(update_fields=[
            "password", "must_change_password",
            "failed_pin_attempts", "pin_locked_until",
        ])

        try:
            from sms.services import sms_pin_changed
            sms_pin_changed(user)
        except Exception:
            pass

        return Response({
            "detail": "PIN updated.",
            "user": MemberProfileSerializer(user).data,
        })


# ---------------------------------------------------------------------------
# Me
# ---------------------------------------------------------------------------
class MeView(APIView):
    """GET /api/v1/me/"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(MemberProfileSerializer(request.user).data)


# ---------------------------------------------------------------------------
# Dashboard summary
# ---------------------------------------------------------------------------
class DashboardSummaryView(APIView):
    """GET /api/v1/me/dashboard/"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        sacco = user.sacco
        if sacco is None:
            return Response(
                {"detail": "This endpoint is for members only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        balance = member_savings_balance(user)
        month_start = timezone.localdate().replace(day=1)

        deposits_this_month = (
            Transaction.objects
            .filter(
                sacco=sacco, member=user,
                type__in=[Transaction.Type.SAVINGS_DEPOSIT, Transaction.Type.SHARE_PURCHASE],
                occurred_on__gte=month_start, is_reversal=False,
            )
            .aggregate(t=Sum("amount"))["t"] or Decimal("0")
        )

        active_loan = (
            Loan.objects
            .filter(sacco=sacco, member=user, status=Loan.Status.ACTIVE)
            .order_by("-created_at").first()
        )
        pending_count = (
            Loan.objects
            .filter(sacco=sacco, member=user, status=Loan.Status.PENDING_APPROVAL)
            .count()
        )

        recent_txns = (
            Transaction.objects
            .filter(sacco=sacco, member=user)
            .order_by("-occurred_on", "-created_at")[:5]
        )
        recent_announcements = (
            Announcement.objects
            .filter(sacco=sacco)
            .order_by("-is_pinned", "-published_at")[:3]
        )
        announcements_count = (
            Announcement.objects.filter(sacco=sacco).count()
            + MemberAnnouncement.objects.filter(sacco=sacco).count()
        )

        payload = {
            "full_name": user.full_name,
            "member_number": user.member_number or "",
            "sacco_name": sacco.name,
            "sacco_code": sacco.sacco_code,
            "savings_balance": balance,
            "deposits_this_month": deposits_this_month,
            "active_loan_outstanding": (
                active_loan.outstanding_balance if active_loan else None
            ),
            "active_loan_progress": (
                active_loan.repayment_progress_pct if active_loan else None
            ),
            "pending_loan_count": pending_count,
            "announcements_count": announcements_count,
            "recent_transactions": TransactionSerializer(recent_txns, many=True).data,
            "recent_announcements": AnnouncementSerializer(recent_announcements, many=True).data,
            "is_in_grace_period": sacco.is_in_grace_period,
            "grace_days_remaining": sacco.days_until_lockout,
            "must_change_password": user.must_change_password,
        }
        return Response(DashboardSummarySerializer(payload).data)


# ---------------------------------------------------------------------------
# Transactions
# ---------------------------------------------------------------------------
class TransactionListView(APIView):
    """GET /api/v1/me/transactions/"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        sacco = user.sacco
        if sacco is None:
            return Response(
                {"detail": "This endpoint is for members only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        qs = (
            Transaction.objects
            .filter(sacco=sacco, member=user)
            .order_by("-occurred_on", "-created_at")
        )

        # Optional filter by type.
        t = request.query_params.get("type")
        if t:
            qs = qs.filter(type=t)

        # Pagination — 50 per page, page param.
        page_size = 50
        try:
            page = max(1, int(request.query_params.get("page", "1")))
        except ValueError:
            page = 1
        offset = (page - 1) * page_size
        total = qs.count()
        items = qs[offset:offset + page_size]

        return Response({
            "count": total,
            "page": page,
            "page_size": page_size,
            "has_next": offset + page_size < total,
            "results": TransactionSerializer(items, many=True).data,
        })


# ---------------------------------------------------------------------------
# Loans
# ---------------------------------------------------------------------------
class LoanListView(APIView):
    """GET /api/v1/me/loans/"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        sacco = user.sacco
        if sacco is None:
            return Response(
                {"detail": "This endpoint is for members only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        qs = (
            Loan.objects
            .filter(sacco=sacco, member=user)
            .prefetch_related("repayments")
            .order_by("-created_at")
        )

        s = request.query_params.get("status")
        if s:
            qs = qs.filter(status=s)

        return Response({
            "count": qs.count(),
            "results": LoanSerializer(qs, many=True).data,
        })


# ---------------------------------------------------------------------------
# Announcements
# ---------------------------------------------------------------------------
class AnnouncementListView(APIView):
    """GET /api/v1/me/announcements/  — SACCO admin + member announcements."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        sacco = user.sacco
        if sacco is None:
            return Response(
                {"detail": "This endpoint is for members only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        admin_anns = (
            Announcement.objects
            .filter(sacco=sacco)
            .order_by("-is_pinned", "-published_at")[:50]
        )
        member_anns = (
            MemberAnnouncement.objects
            .filter(sacco=sacco)
            .select_related("author")
            .order_by("-is_pinned", "-created_at")[:50]
        )

        return Response({
            "admin_announcements": AnnouncementSerializer(admin_anns, many=True).data,
            "member_announcements": MemberAnnouncementSerializer(
                member_anns, many=True, context={"request": request}
            ).data,
        })


class MemberAnnouncementCreateView(APIView):
    """POST /api/v1/me/announcements/"""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        sacco = user.sacco
        if sacco is None:
            return Response(
                {"detail": "This endpoint is for members only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        title = (request.data.get("title") or "").strip()
        body = (request.data.get("body") or "").strip()
        tag = (request.data.get("tag") or "GENERAL").upper()

        if not title:
            return Response(
                {"detail": "Title is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(title) > 160:
            return Response(
                {"detail": "Title must be 160 characters or fewer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(body) < 5:
            return Response(
                {"detail": "Body must be at least 5 characters."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(body) > 2000:
            return Response(
                {"detail": "Body must be 2000 characters or fewer."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        valid_tags = {t[0] for t in MemberAnnouncement.Tag.choices}
        if tag not in valid_tags:
            return Response(
                {"detail": f"Invalid tag. Allowed: {sorted(valid_tags)}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ann = MemberAnnouncement.objects.create(
            sacco=sacco,
            author=user,
            title=title,
            body=body,
            tag=tag,
        )
        return Response(
            MemberAnnouncementSerializer(ann, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------
def _month_keys(months_back: int = 12):
    today = timezone.localdate()
    keys = []
    for i in range(months_back - 1, -1, -1):
        d = today.replace(day=1) - timedelta(days=i * 30)
        keys.append(d.strftime("%b %y"))
    return keys


class AnalyticsSavingsTrendView(APIView):
    """GET /api/v1/analytics/savings-trend/"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        sacco = user.sacco
        if sacco is None:
            return Response(
                {"detail": "Members only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        today = timezone.localdate()
        twelve_ago = today.replace(day=1) - timedelta(days=365)

        rows = (
            Transaction.objects
            .filter(sacco=sacco, occurred_on__gte=twelve_ago, is_reversal=False)
            .annotate(m=TruncMonth("occurred_on"))
            .values("m", "type")
            .annotate(total=Sum("amount"))
        )

        buckets: dict[str, float] = {}
        for r in rows:
            key = r["m"].strftime("%b %y") if r["m"] else ""
            amount = float(r["total"] or 0)
            if r["type"] in ("SAVINGS_DEPOSIT", "SHARE_PURCHASE"):
                buckets[key] = buckets.get(key, 0) + amount
            elif r["type"] == "WITHDRAWAL":
                buckets[key] = buckets.get(key, 0) - amount

        labels = _month_keys(12)
        data = [buckets.get(label, 0) for label in labels]
        return Response(SavingsTrendSerializer({"labels": labels, "data": data}).data)


class AnalyticsLoanPortfolioView(APIView):
    """GET /api/v1/analytics/loan-portfolio/"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        sacco = user.sacco
        if sacco is None:
            return Response(
                {"detail": "Members only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        base = Loan.objects.filter(sacco=sacco)
        payload = {
            "labels": ["Active", "Paid", "Pending", "Defaulted"],
            "data": [
                base.filter(status=Loan.Status.ACTIVE).count(),
                base.filter(status=Loan.Status.PAID).count(),
                base.filter(status=Loan.Status.PENDING_APPROVAL).count(),
                base.filter(status=Loan.Status.DEFAULTED).count(),
            ],
            "colors": ["#2E8B57", "#0E7490", "#F59E0B", "#DC2626"],
        }
        return Response(LoanPortfolioSerializer(payload).data)


class AnalyticsMemberGrowthView(APIView):
    """GET /api/v1/analytics/member-growth/"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        sacco = user.sacco
        if sacco is None:
            return Response(
                {"detail": "Members only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        today = timezone.localdate()
        twelve_ago = today.replace(day=1) - timedelta(days=365)

        rows = (
            User.objects
            .filter(sacco=sacco, role=Role.MEMBER, date_joined__gte=twelve_ago)
            .annotate(m=TruncMonth("date_joined"))
            .values("m")
            .annotate(c=Count("id"))
        )
        buckets = {r["m"].strftime("%b %y"): r["c"] for r in rows if r["m"]}

        labels = _month_keys(12)
        data = [buckets.get(label, 0) for label in labels]
        return Response(MemberGrowthSerializer({"labels": labels, "data": data}).data)


class AnalyticsTopSaversView(APIView):
    """GET /api/v1/analytics/top-savers/"""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        sacco = user.sacco
        if sacco is None:
            return Response(
                {"detail": "Members only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        members = (
            sacco.users.filter(role=Role.MEMBER).only("id", "full_name")[:200]
        )
        rows = [
            {"name": m.full_name, "balance": float(member_savings_balance(m))}
            for m in members
        ]
        rows.sort(key=lambda r: r["balance"], reverse=True)
        top = rows[:10]
        return Response(TopSaversSerializer({
            "labels": [r["name"] for r in top],
            "data": [r["balance"] for r in top],
        }).data)


class AnalyticsRankingsView(APIView):
    """
    GET /api/v1/analytics/rankings/
    Same privacy rule as the web: names + ranks + badges, amounts only for me.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        sacco = user.sacco
        if sacco is None:
            return Response(
                {"detail": "Members only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        members = sacco.users.filter(role=Role.MEMBER)
        rows = [
            {"user": m, "balance": member_savings_balance(m)}
            for m in members
        ]
        rows.sort(key=lambda r: r["balance"], reverse=True)

        ranked = []
        rank = 0
        last_balance = None
        for i, r in enumerate(rows, start=1):
            if r["balance"] != last_balance:
                rank = i
                last_balance = r["balance"]
            ranked.append({"user": r["user"], "balance": r["balance"], "rank": rank})

        for r in ranked:
            b = r["balance"]
            if b >= Decimal("500000"):
                r["badge"] = "Platinum"
            elif b >= Decimal("200000"):
                r["badge"] = "Gold"
            elif b >= Decimal("50000"):
                r["badge"] = "Silver"
            else:
                r["badge"] = "Bronze"

        me = user
        my_row = next((r for r in ranked if r["user"].id == me.id), None)

        payload = {
            "my_rank": my_row["rank"] if my_row else None,
            "my_badge": my_row["badge"] if my_row else "",
            "my_balance": my_row["balance"] if my_row else None,
            "total_members": len(ranked),
            "rows": [
                {
                    "rank": r["rank"],
                    "name": r["user"].full_name,
                    "member_number": r["user"].member_number or "",
                    "badge": r["badge"],
                    "is_me": r["user"].id == me.id,
                    "balance": r["balance"] if r["user"].id == me.id else None,
                }
                for r in ranked
            ],
        }
        return Response(RankingsSerializer(payload).data)