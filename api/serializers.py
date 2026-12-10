"""DRF serializers for the SaccoPay mobile API."""
from __future__ import annotations

import re

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from rest_framework import serializers

from accounts.managers import derive_username, normalize_phone
from ledger.models import Transaction
from loans.models import Loan, LoanRepayment
from saccos.models import Announcement, MemberAnnouncement

User = get_user_model()

PIN_RE = re.compile(r"^\d{4,}$")


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
class LoginSerializer(serializers.Serializer):
    """
    Login is (SACCO code optional) + phone + PIN.
    Super admins leave SACCO code blank.
    """

    sacco_code = serializers.CharField(max_length=16, required=False, allow_blank=True)
    phone_number = serializers.CharField(max_length=20)
    pin = serializers.CharField(write_only=True)

    def validate_sacco_code(self, value: str) -> str:
        return (value or "").strip().upper()

    def validate_phone_number(self, value: str) -> str:
        try:
            return normalize_phone(value)
        except Exception:
            raise serializers.ValidationError("Enter a valid Ugandan phone number.")

    def validate_pin(self, value: str) -> str:
        value = (value or "").strip()
        if not PIN_RE.match(value):
            raise serializers.ValidationError("PIN must be at least 4 digits.")
        return value

    def validate(self, attrs):
        request = self.context.get("request")
        sacco_code = attrs.get("sacco_code", "")
        phone = attrs["phone_number"]
        pin = attrs["pin"]

        from saccos.models import SACCO

        sacco = None
        if sacco_code:
            try:
                sacco = SACCO.objects.get(sacco_code=sacco_code)
            except SACCO.DoesNotExist:
                raise serializers.ValidationError(
                    {"detail": "Invalid SACCO code."}
                )
            if not sacco.is_active:
                raise serializers.ValidationError(
                    {"detail": "This SACCO is not active."}
                )

        if sacco is None:
            # Super admin path
            user = User.objects.filter(
                sacco__isnull=True, phone_number=phone, role="SUPER_ADMIN"
            ).first()
        else:
            user = User.objects.filter(sacco=sacco, phone_number=phone).first()

        if user is None:
            raise serializers.ValidationError(
                {"detail": "Invalid login. Check your SACCO code, phone and PIN."}
            )
        if user.is_pin_locked:
            raise serializers.ValidationError(
                {"detail": f"Account locked until {user.pin_locked_until:%H:%M}."}
            )
        if not user.is_active:
            raise serializers.ValidationError(
                {"detail": "Your account is disabled. Contact your SACCO."}
            )

        authed = authenticate(
            request=request,
            username=derive_username(sacco, phone),
            password=pin,
        )
        if authed is None:
            user.register_failed_pin()
            remaining = max(0, getattr(settings, "PIN_MAX_FAILED_ATTEMPTS", 5)
                            - (user.failed_pin_attempts or 0))
            if user.is_pin_locked:
                raise serializers.ValidationError(
                    {"detail": "Too many failed attempts. Account locked."}
                )
            raise serializers.ValidationError(
                {"detail": f"Invalid PIN. {remaining} attempt{'s' if remaining != 1 else ''} remaining."}
            )

        authed.reset_pin_lock()
        attrs["user"] = authed
        return attrs


class SetNewPinSerializer(serializers.Serializer):
    current_pin = serializers.CharField(write_only=True)
    new_pin = serializers.CharField(write_only=True)

    def validate_current_pin(self, value: str) -> str:
        value = (value or "").strip()
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError("Current PIN is incorrect.")
        return value

    def validate_new_pin(self, value: str) -> str:
        value = (value or "").strip()
        if not PIN_RE.match(value):
            raise serializers.ValidationError("PIN must be at least 4 digits.")
        if value in ("1234", "0000", "1111", "2222", "3333"):
            raise serializers.ValidationError("Choose a less obvious PIN.")
        user = self.context["request"].user
        if user.phone_number.endswith(value[-4:]):
            raise serializers.ValidationError("PIN must not match your phone number.")
        return value


# ---------------------------------------------------------------------------
# User / profile
# ---------------------------------------------------------------------------
class MemberProfileSerializer(serializers.ModelSerializer):
    sacco_code = serializers.CharField(source="sacco.sacco_code", read_only=True)
    sacco_name = serializers.CharField(source="sacco.name", read_only=True)
    support_phone = serializers.CharField(source="sacco.support_phone", read_only=True)
    role_label = serializers.CharField(read_only=True)

    class Meta:
        model = User
        fields = (
            "id", "full_name", "phone_number", "member_number", "national_id",
            "role", "role_label", "sub_role",
            "sacco_code", "sacco_name", "support_phone",
            "must_change_password", "date_joined", "last_login",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------
class TransactionSerializer(serializers.ModelSerializer):
    type_display = serializers.CharField(source="get_type_display", read_only=True)
    method_display = serializers.CharField(source="get_method_display", read_only=True)
    signed_amount = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    reversal_of_id = serializers.IntegerField(source="reversal_of.id", read_only=True, allow_null=True)

    class Meta:
        model = Transaction
        fields = (
            "id", "type", "type_display", "amount", "signed_amount",
            "method", "method_display", "reference", "notes",
            "occurred_on", "is_reversal", "reversal_of_id", "created_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Loans
# ---------------------------------------------------------------------------
class LoanRepaymentSerializer(serializers.ModelSerializer):
    method_display = serializers.CharField(source="get_method_display", read_only=True)

    class Meta:
        model = LoanRepayment
        fields = (
            "id", "amount", "method", "method_display", "reference",
            "notes", "paid_on", "is_reversal", "created_at",
        )
        read_only_fields = fields


class LoanSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    member_name = serializers.CharField(source="member.full_name", read_only=True)
    member_number = serializers.CharField(source="member.member_number", read_only=True)
    outstanding_balance = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    amount_repaid = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    repayment_progress_pct = serializers.IntegerField(read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)
    days_overdue = serializers.IntegerField(read_only=True)
    repayments = LoanRepaymentSerializer(many=True, read_only=True)

    class Meta:
        model = Loan
        fields = (
            "id", "loan_number", "principal", "interest_rate", "total_payable",
            "status", "status_display",
            "outstanding_balance", "amount_repaid", "repayment_progress_pct",
            "is_overdue", "days_overdue",
            "disbursed_on", "due_date", "approved_at", "rejection_reason",
            "member_name", "member_number", "repayments",
            "created_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Announcements
# ---------------------------------------------------------------------------
class AnnouncementSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source="created_by.full_name", read_only=True)

    class Meta:
        model = Announcement
        fields = (
            "id", "title", "body", "is_pinned",
            "author_name", "published_at",
        )
        read_only_fields = fields


class MemberAnnouncementSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.full_name", read_only=True)
    author_member_number = serializers.CharField(source="author.member_number", read_only=True)
    tag_display = serializers.CharField(source="get_tag_display", read_only=True)
    is_mine = serializers.SerializerMethodField()

    class Meta:
        model = MemberAnnouncement
        fields = (
            "id", "title", "body", "tag", "tag_display",
            "author_name", "author_member_number",
            "is_pinned", "is_mine", "created_at", "updated_at",
        )
        read_only_fields = (
            "id", "author_name", "author_member_number",
            "tag_display", "is_mine", "created_at", "updated_at",
        )

    def get_is_mine(self, obj) -> bool:
        req = self.context.get("request")
        return bool(req and req.user.is_authenticated and obj.author_id == req.user.id)


# ---------------------------------------------------------------------------
# Dashboard summary
# ---------------------------------------------------------------------------
class DashboardSummarySerializer(serializers.Serializer):
    """
    Aggregated view for the member app home screen.
    Read-only, non-model serializer.
    """

    full_name = serializers.CharField()
    member_number = serializers.CharField(allow_blank=True)
    sacco_name = serializers.CharField()
    sacco_code = serializers.CharField()
    savings_balance = serializers.DecimalField(max_digits=14, decimal_places=2)
    deposits_this_month = serializers.DecimalField(max_digits=14, decimal_places=2)
    active_loan_outstanding = serializers.DecimalField(max_digits=14, decimal_places=2, allow_null=True)
    active_loan_progress = serializers.IntegerField(allow_null=True)
    pending_loan_count = serializers.IntegerField()
    announcements_count = serializers.IntegerField()
    recent_transactions = TransactionSerializer(many=True)
    recent_announcements = AnnouncementSerializer(many=True)
    is_in_grace_period = serializers.BooleanField()
    grace_days_remaining = serializers.IntegerField()
    must_change_password = serializers.BooleanField()


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------
class SavingsTrendSerializer(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField())
    data = serializers.ListField(child=serializers.FloatField())


class LoanPortfolioSerializer(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField())
    data = serializers.ListField(child=serializers.IntegerField())
    colors = serializers.ListField(child=serializers.CharField(), required=False)


class MemberGrowthSerializer(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField())
    data = serializers.ListField(child=serializers.IntegerField())


class TopSaversSerializer(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField())
    data = serializers.ListField(child=serializers.FloatField())


class RankingRowSerializer(serializers.Serializer):
    rank = serializers.IntegerField()
    name = serializers.CharField()
    member_number = serializers.CharField(allow_blank=True)
    badge = serializers.CharField()
    is_me = serializers.BooleanField()
    balance = serializers.DecimalField(
        max_digits=14, decimal_places=2, allow_null=True,
        help_text="Only populated when is_me is true.",
    )


class RankingsSerializer(serializers.Serializer):
    my_rank = serializers.IntegerField(allow_null=True)
    my_badge = serializers.CharField(allow_blank=True)
    my_balance = serializers.DecimalField(max_digits=14, decimal_places=2, allow_null=True)
    total_members = serializers.IntegerField()
    rows = RankingRowSerializer(many=True)