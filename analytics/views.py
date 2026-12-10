"""Analytics dashboard + 4 Chart.js data endpoints."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from accounts.mixins import SaccoAdminAnyMixin
from accounts.models import Role, User
from ledger.models import Transaction, member_savings_balance
from loans.models import Loan


def _month_labels(months: int) -> list[str]:
    """Return ['Jan 26', 'Feb 26', ...] for the last N months, oldest first."""
    today = timezone.localdate()
    labels = []
    for i in range(months - 1, -1, -1):
        d = today.replace(day=1) - timedelta(days=i * 30)
        labels.append(d.strftime("%b %y"))
    return labels


def _month_floor(d: date) -> date:
    return d.replace(day=1)


class AnalyticsDashboard(SaccoAdminAnyMixin, View):
    template_name = "analytics/dashboard.html"

    def get(self, request):
        from django.db.models import Q

        sacco = request.sacco
        members_count = User.objects.filter(sacco=sacco, role=Role.MEMBER).count()
        this_month_start = _month_floor(timezone.localdate())

        new_members_this_month = User.objects.filter(
            sacco=sacco, role=Role.MEMBER, date_joined__gte=this_month_start,
        ).count()

        sms_cost = (
            sacco.sms_logs
            .filter(created_at__gte=this_month_start)
            .aggregate(t=Sum("cost"))["t"] or Decimal("0")
        )

        # Simple repayment rate
        total_due = (
            Loan.objects
            .filter(sacco=sacco, status__in=[Loan.Status.ACTIVE, Loan.Status.PAID])
            .aggregate(t=Sum("total_payable"))["t"] or Decimal("0")
        )
        total_repaid = (
            Loan.objects
            .filter(sacco=sacco, status=Loan.Status.PAID)
            .aggregate(t=Sum("total_payable"))["t"] or Decimal("0")
        )
        repayment_rate = int((total_repaid / total_due) * 100) if total_due > 0 else 0

        return render(request, self.template_name, {
            "members_count": members_count,
            "new_members_this_month": new_members_this_month,
            "sms_cost": sms_cost,
            "repayment_rate": repayment_rate,
        })


# ---------------------------------------------------------------------------
# Chart data endpoints (JSON — called from analytics template via fetch)
# ---------------------------------------------------------------------------
class SavingsTrendData(SaccoAdminAnyMixin, View):
    def get(self, request):
        # Sum deposits per month, minus withdrawals per month, last 12 months.
        today = timezone.localdate()
        twelve_ago = today.replace(day=1) - timedelta(days=365)
        rows = (
            Transaction.objects
            .filter(sacco=request.sacco, occurred_on__gte=twelve_ago, is_reversal=False)
            .annotate(m=TruncMonth("occurred_on"))
            .values("m", "type")
            .annotate(total=Sum("amount"))
        )
        # Bucket into month→net
        buckets: dict[str, Decimal] = {}
        for r in rows:
            key = r["m"].strftime("%b %y") if r["m"] else ""
            amount = r["total"] or Decimal("0")
            if r["type"] in ("SAVINGS_DEPOSIT", "SHARE_PURCHASE"):
                buckets[key] = buckets.get(key, Decimal("0")) + amount
            elif r["type"] == "WITHDRAWAL":
                buckets[key] = buckets.get(key, Decimal("0")) - amount

        labels = _month_labels(12)
        data = [float(buckets.get(label, 0)) for label in labels]
        return JsonResponse({"labels": labels, "data": data})


class LoanPortfolioData(SaccoAdminAnyMixin, View):
    def get(self, request):
        base = Loan.objects.filter(sacco=request.sacco)
        active = base.filter(status=Loan.Status.ACTIVE).count()
        paid = base.filter(status=Loan.Status.PAID).count()
        pending = base.filter(status=Loan.Status.PENDING_APPROVAL).count()
        defaulted = base.filter(status=Loan.Status.DEFAULTED).count()
        return JsonResponse({
            "labels": ["Active", "Paid", "Pending", "Defaulted"],
            "data": [active, paid, pending, defaulted],
            "colors": ["#2E8B57", "#0E7490", "#F59E0B", "#DC2626"],
        })


class MemberGrowthData(SaccoAdminAnyMixin, View):
    def get(self, request):
        today = timezone.localdate()
        twelve_ago = today.replace(day=1) - timedelta(days=365)
        rows = (
            User.objects
            .filter(sacco=request.sacco, role=Role.MEMBER, date_joined__gte=twelve_ago)
            .annotate(m=TruncMonth("date_joined"))
            .values("m")
            .annotate(c=Count("id"))
        )
        buckets = {r["m"].strftime("%b %y"): r["c"] for r in rows if r["m"]}
        labels = _month_labels(12)
        data = [buckets.get(label, 0) for label in labels]
        return JsonResponse({"labels": labels, "data": data})


class TopSaversData(SaccoAdminAnyMixin, View):
    def get(self, request):
        members = (
            User.objects
            .filter(sacco=request.sacco, role=Role.MEMBER)
            .order_by("full_name")[:100]  # cap to keep the query cheap
        )
        rows = [
            {"name": m.full_name, "balance": float(member_savings_balance(m))}
            for m in members
        ]
        rows.sort(key=lambda r: r["balance"], reverse=True)
        top = rows[:10]
        return JsonResponse({
            "labels": [r["name"] for r in top],
            "data": [r["balance"] for r in top],
        })