"""SMS dispatch via Yoola SMS. Never blocks the primary business write."""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from accounts.managers import normalize_phone
from saccos.models import SACCO, SmsLog, SmsTemplate

logger = logging.getLogger("sms")


class SmsError(Exception):
    """Hard, caller-actionable errors (bad phone, missing template)."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def normalize_phone_for_sms(raw: str) -> str:
    """Yoola expects E.164 (e.g. +256778123456)."""
    return normalize_phone(raw)


def render_template(name: str, context: dict) -> str:
    tpl = SmsTemplate.objects.filter(name=name, is_active=True).first()
    if not tpl:
        raise SmsError(f"SMS template {name!r} is missing or inactive.")
    try:
        return tpl.body.format(**context)
    except KeyError as exc:
        raise SmsError(f"Template {name!r} missing placeholder {exc}") from exc


def check_rate_limit(phone: str, sacco: SACCO | None) -> bool:
    limit = getattr(settings, "SMS_DAILY_LIMIT_PER_PHONE", 3)
    cutoff = timezone.now() - timedelta(hours=24)
    n = SmsLog.objects.filter(
        phone=phone,
        status__in=[SmsLog.Status.SENT, SmsLog.Status.QUEUED],
        created_at__gte=cutoff,
    ).count()
    return n < limit


# ---------------------------------------------------------------------------
# Yoola HTTP client — stdlib only, no extra deps
# ---------------------------------------------------------------------------
def _yoola_send(phone: str, message: str) -> dict:
    """
    POST to Yoola's /send endpoint.

    Required body:
        {
            "phone":   "+256778123456",
            "message": "...",
            "api_key": "<your api key>"
        }
    """
    api_key = getattr(settings, "YOOLA_API_KEY", "")
    if not api_key:
        raise SmsError("YOOLA_API_KEY missing.")
    base = getattr(settings, "YOOLA_API_BASE", "").rstrip("/")
    if not base:
        raise SmsError("YOOLA_API_BASE missing.")

    payload = {
        "phone": phone,
        "message": message,
        "api_key": api_key,
    }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url=f"{base}/send",
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return json.loads(raw)
            except json.JSONDecodeError as exc:
                raise SmsError(f"Yoola returned non-JSON: {raw[:300]}") from exc
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise SmsError(f"Yoola HTTP {exc.code}: {body[:400]}") from exc
    except urllib.error.URLError as exc:
        raise SmsError(f"Yoola network error: {exc.reason}") from exc
    except Exception as exc:
        raise SmsError(f"Yoola unexpected error: {exc}") from exc


# ---------------------------------------------------------------------------
# Core send
# ---------------------------------------------------------------------------
def send_sms(
    *,
    sacco: SACCO | None,
    phone: str,
    template_name: str,
    context: dict,
) -> SmsLog:
    """Render + send one SMS via Yoola. Always returns a log row."""
    # 1) Normalize
    try:
        normalized = normalize_phone_for_sms(phone)
    except Exception as exc:
        return SmsLog.objects.create(
            sacco=sacco,
            phone=phone or "",
            message="(invalid phone)",
            template_name=template_name,
            provider=SmsLog.Provider.NONE,
            status=SmsLog.Status.FAILED,
            error=str(exc),
        )

    # 2) Render
    try:
        body = render_template(template_name, context)
    except SmsError as exc:
        return SmsLog.objects.create(
            sacco=sacco,
            phone=normalized,
            message="",
            template_name=template_name,
            provider=SmsLog.Provider.NONE,
            status=SmsLog.Status.FAILED,
            error=str(exc),
        )

    # 3) Rate limit
    if not check_rate_limit(normalized, sacco):
        return SmsLog.objects.create(
            sacco=sacco,
            phone=normalized,
            message=body,
            template_name=template_name,
            provider=SmsLog.Provider.NONE,
            status=SmsLog.Status.SKIPPED,
            error="Daily rate limit reached.",
        )

    # 4) Log queued
    log = SmsLog.objects.create(
        sacco=sacco,
        phone=normalized,
        message=body,
        template_name=template_name,
        provider=SmsLog.Provider.AFRICAS_TALKING,
        status=SmsLog.Status.QUEUED,
    )

    # 5) Provider call
    if not getattr(settings, "SMS_ENABLED", True):
        log.status = SmsLog.Status.SKIPPED
        log.error = "SMS disabled via SMS_ENABLED=0."
        log.save(update_fields=["status", "error"])
        return log

    try:
        response = _yoola_send(normalized, body)

        message_id = (
            response.get("message_id")
            or response.get("messageId")
            or response.get("id")
            or response.get("sms_id")
            or response.get("reference")
            or response.get("data", {}).get("message_id")
            or response.get("data", {}).get("sms_id")
            or ""
        )
        provider_status = str(
            response.get("status")
            or response.get("data", {}).get("status")
            or "sent"
        ).lower()

        cost_raw = response.get("cost") or response.get("data", {}).get("cost")
        if cost_raw:
            try:
                log.cost = Decimal(str(cost_raw))
            except Exception:
                pass

        log.message_id = str(message_id)[:80]
        ok = provider_status in ("sent", "success", "queued", "accepted", "ok", "200")
        log.status = SmsLog.Status.SENT if ok else SmsLog.Status.FAILED
        if not ok:
            log.error = json.dumps(response)[:2000]
        log.sent_at = timezone.now()
        log.save(update_fields=["status", "message_id", "cost", "error", "sent_at"])
    except SmsError as exc:
        log.status = SmsLog.Status.FAILED
        log.error = str(exc)[:2000]
        log.save(update_fields=["status", "error"])
    except Exception as exc:
        logger.exception("Yoola send failed unexpectedly")
        log.status = SmsLog.Status.FAILED
        log.error = str(exc)[:2000]
        log.save(update_fields=["status", "error"])

    return log


# ---------------------------------------------------------------------------
# Convenience wrappers
# ---------------------------------------------------------------------------
def sms_member_temp_pin(sacco, member, temp_pin, platform_url):
    return send_sms(
        sacco=sacco,
        phone=member.phone_number,
        template_name="MEMBER_TEMP_PIN",
        context={
            "sacco_name": sacco.name,
            "sacco_code": sacco.sacco_code,
            "temp_pin": temp_pin,
            "platform_url": platform_url,
        },
    )


def sms_loan_due_7_days(loan):
    return send_sms(
        sacco=loan.sacco,
        phone=loan.member.phone_number,
        template_name="LOAN_DUE_7_DAYS",
        context={
            "name": loan.member.full_name.split()[0],
            "loan_number": loan.loan_number,
            "sacco_name": loan.sacco.name,
            "amount": f"{loan.outstanding_balance:,.2f}",
        },
    )


def sms_loan_due_1_day(loan):
    return send_sms(
        sacco=loan.sacco,
        phone=loan.member.phone_number,
        template_name="LOAN_DUE_1_DAY",
        context={
            "loan_number": loan.loan_number,
            "amount": f"{loan.outstanding_balance:,.2f}",
        },
    )


def sms_loan_overdue(loan):
    return send_sms(
        sacco=loan.sacco,
        phone=loan.member.phone_number,
        template_name="LOAN_OVERDUE",
        context={
            "loan_number": loan.loan_number,
            "days": loan.days_overdue,
            "amount": f"{loan.outstanding_balance:,.2f}",
            "support_phone": loan.sacco.support_phone
                             or getattr(settings, "SACCOPAY_PLATFORM_PHONE", ""),
        },
    )


def sms_monthly_summary(sacco, member, month_label, opening, deposits, closing, loan_outstanding):
    return send_sms(
        sacco=sacco,
        phone=member.phone_number,
        template_name="MONTHLY_SAVINGS_SUMMARY",
        context={
            "name": member.full_name.split()[0],
            "month": month_label,
            "sacco_name": sacco.name,
            "opening": f"{opening:,.2f}",
            "deposits": f"{deposits:,.2f}",
            "closing": f"{closing:,.2f}",
            "loan_outstanding": f"{loan_outstanding:,.2f}",
        },
    )


def sms_license_warning(sacco, days_remaining):
    admin = sacco.users.filter(role="SACCO_ADMIN").order_by("date_joined").first()
    if not admin:
        return None
    return send_sms(
        sacco=sacco,
        phone=admin.phone_number,
        template_name="LICENSE_EXPIRY_WARNING",
        context={
            "name": admin.full_name.split()[0],
            "sacco_name": sacco.name,
            "expiry_date": sacco.subscription_expiry.isoformat() if sacco.subscription_expiry else "—",
            "days_remaining": days_remaining,
            "platform_phone": getattr(settings, "SACCOPAY_PLATFORM_PHONE", ""),
        },
    )


def sms_license_locked(sacco):
    admin = sacco.users.filter(role="SACCO_ADMIN").order_by("date_joined").first()
    if not admin:
        return None
    return send_sms(
        sacco=sacco,
        phone=admin.phone_number,
        template_name="LICENSE_LOCKED",
        context={
            "sacco_name": sacco.name,
            "platform_phone": getattr(settings, "SACCOPAY_PLATFORM_PHONE", ""),
        },
    )


def sms_license_renewed(sacco, new_expiry):
    admin = sacco.users.filter(role="SACCO_ADMIN").order_by("date_joined").first()
    if not admin:
        return None
    return send_sms(
        sacco=sacco,
        phone=admin.phone_number,
        template_name="LICENSE_RENEWED",
        context={"new_expiry": new_expiry.isoformat()},
    )


def sms_pin_changed(user, when=None):
    """Notify the user that they changed their own PIN."""
    when = when or timezone.now()
    sacco = getattr(user, "sacco", None)
    if sacco is None:
        return None
    return send_sms(
        sacco=sacco,
        phone=user.phone_number,
        template_name="PIN_CHANGED",
        context={
            "name": (user.full_name or "there").split()[0],
            "sacco_name": sacco.name,
            "when": when.strftime("%d %b %Y %H:%M"),
            "support_phone": sacco.support_phone or "",
        },
    )


def sms_admin_custom(sacco, member, body):
    return send_sms(
        sacco=sacco,
        phone=member.phone_number,
        template_name="ADMIN_CUSTOM_MESSAGE",
        context={
            "sacco_name": sacco.name,
            "body": body,
        },
    )


def send_custom_batch(sacco, members, body):
    """Send to multiple recipients. Returns list of (member, SmsLog)."""
    results = []
    for member in members:
        log = send_sms(
            sacco=sacco,
            phone=member.phone_number,
            template_name="ADMIN_CUSTOM_MESSAGE",
            context={"sacco_name": sacco.name, "body": body},
        )
        results.append((member, log))
    return results


# ---------------------------------------------------------------------------
# OTP on every PIN issuance — single canonical function
# ---------------------------------------------------------------------------
def sms_otp_issued(user, pin, when=None, reason="new"):
    """
    Send the recipient an SMS containing their newly issued PIN.

    Every code path that creates or resets a PIN must call this exactly once
    after the user is saved. `reason` should be "new" or "reset".

    We reuse ADMIN_CUSTOM_MESSAGE (body prefix "{sacco_name}: {body}") as the
    transport wrapper so no new SMS template row is needed.
    """
    when = when or timezone.now()
    sacco = getattr(user, "sacco", None)
    if sacco is None:
        return None

    verb = "issued" if reason == "new" else "reset"
    body = (
        f"Hi {(user.full_name or 'there').split()[0]}, your PIN for "
        f"{sacco.name} was {verb} on {when.strftime('%d %b %Y %H:%M')}. "
        f"PIN: {pin}. Change it on first login at app.saccopay.ug. "
        f"If this wasn't you, contact {sacco.support_phone or 'your SACCO'}."
    )
    return send_sms(
        sacco=sacco,
        phone=user.phone_number,
        template_name="ADMIN_CUSTOM_MESSAGE",
        context={
            "sacco_name": sacco.name,
            "body": body,
        },
    )