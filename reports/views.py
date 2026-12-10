"""Reports: CSV + PDF exports. Read-only for all SACCO admins."""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal

from django.http import HttpResponse
from django.shortcuts import render
from django.views import View

from accounts.mixins import SaccoAdminAnyMixin
from ledger.models import Transaction, member_savings_balance
from loans.models import Loan


# ---------------------------------------------------------------------------
# Reports index
# ---------------------------------------------------------------------------
class ReportsIndexView(SaccoAdminAnyMixin, View):
    template_name = "reports/index.html"

    def get(self, request):
        return render(request, self.template_name, {})


# ---------------------------------------------------------------------------
# CSV exports
# ---------------------------------------------------------------------------
class SavingsCsvView(SaccoAdminAnyMixin, View):
    def get(self, request):
        today = date.today().isoformat()
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="savings-{today}.csv"'
        writer = csv.writer(response)
        writer.writerow(["Date", "Member", "Member #", "Type", "Method", "Amount (UGX)", "Reference", "Reversal"])
        qs = (
            Transaction.objects
            .filter(sacco=request.sacco)
            .select_related("member")
            .order_by("occurred_on", "created_at")
        )
        for t in qs:
            writer.writerow([
                t.occurred_on.isoformat(),
                t.member.full_name,
                t.member.member_number,
                t.get_type_display(),
                t.get_method_display(),
                f"{t.amount:.2f}",
                t.reference,
                "yes" if t.is_reversal else "",
            ])
        return response


class LoansCsvView(SaccoAdminAnyMixin, View):
    def get(self, request):
        today = date.today().isoformat()
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="loans-{today}.csv"'
        writer = csv.writer(response)
        writer.writerow([
            "Loan #", "Member", "Principal", "Rate (%)", "Total payable",
            "Repaid", "Outstanding", "Status", "Disbursed", "Due",
        ])
        qs = Loan.objects.filter(sacco=request.sacco).select_related("member").order_by("loan_number")
        for l in qs:
            writer.writerow([
                l.loan_number,
                l.member.full_name,
                f"{l.principal:.2f}",
                f"{l.interest_rate:.2f}",
                f"{l.total_payable:.2f}",
                f"{l.amount_repaid:.2f}",
                f"{l.outstanding_balance:.2f}",
                l.get_status_display(),
                l.disbursed_on.isoformat() if l.disbursed_on else "",
                l.due_date.isoformat() if l.due_date else "",
            ])
        return response


# ---------------------------------------------------------------------------
# PDF (ReportLab) — simple statements
# ---------------------------------------------------------------------------
class SavingsPdfView(SaccoAdminAnyMixin, View):
    def get(self, request):
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        today = date.today().isoformat()
        response = HttpResponse(content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="savings-{today}.pdf"'

        doc = SimpleDocTemplate(
            response, pagesize=A4,
            leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24,
        )
        styles = getSampleStyleSheet()
        story = [
            Paragraph(f"<b>{request.sacco.name}</b>", styles["Heading2"]),
            Paragraph(f"Savings ledger — generated {today}", styles["Normal"]),
            Spacer(1, 12),
        ]

        data = [["Date", "Member", "Type", "Amount (UGX)", "Reference"]]
        qs = (
            Transaction.objects
            .filter(sacco=request.sacco)
            .select_related("member")
            .order_by("-occurred_on", "-created_at")[:200]
        )
        for t in qs:
            data.append([
                t.occurred_on.isoformat(),
                t.member.full_name,
                t.get_type_display(),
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
        doc.build(story)
        return response