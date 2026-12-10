"""Seed the SaccoPay SMS templates. Safe to run repeatedly."""
from __future__ import annotations

from django.core.management.base import BaseCommand

from saccos.models import SmsTemplate


TEMPLATES = [
    (
        "MEMBER_TEMP_PIN",
        "Welcome to {sacco_name}! SACCO code: {sacco_code}. "
        "Temp PIN: {temp_pin}. Login at {platform_url}. Change PIN on first login.",
    ),
    (
        "LOAN_DUE_7_DAYS",
        "Hi {name}, loan {loan_number} at {sacco_name} due in 7 days. "
        "Outstanding: UGX {amount}.",
    ),
    (
        "LOAN_DUE_1_DAY",
        "REMINDER: Loan {loan_number} due TOMORROW. Outstanding: UGX {amount}.",
    ),
    (
        "LOAN_OVERDUE",
        "OVERDUE: Loan {loan_number} is {days} days overdue. "
        "Outstanding: UGX {amount}. Contact {support_phone}.",
    ),
    (
        "MONTHLY_SAVINGS_SUMMARY",
        "Hi {name}, {month} summary at {sacco_name}: "
        "Opening: UGX {opening} | Deposits: UGX {deposits} | Closing: UGX {closing} | "
        "Loans: UGX {loan_outstanding}. Keep saving!",
    ),
    (
        "LICENSE_EXPIRY_WARNING",
        "Hi {name}, {sacco_name} license expired {expiry_date}. "
        "{days_remaining} days before lockout. Contact platform owner: {platform_phone}.",
    ),
    (
        "LICENSE_LOCKED",
        "URGENT: {sacco_name} is LOCKED. Contact platform owner at {platform_phone}.",
    ),
    (
        "LICENSE_RENEWED",
        "License renewed until {new_expiry}. Full access restored.",
    ),
    (
        "PIN_CHANGED",
        "Hi {name}, your PIN at {sacco_name} was changed on {when}. "
        "If this wasn't you, contact {support_phone} immediately.",
    ),
    (
        "ADMIN_CUSTOM_MESSAGE",
        "{sacco_name}: {body}",
    ),
]


class Command(BaseCommand):
    help = "Seed/update the SaccoPay SMS templates."

    def handle(self, *args, **opts):
        created = 0
        updated = 0
        for name, body in TEMPLATES:
            obj, was_created = SmsTemplate.objects.update_or_create(
                name=name, defaults={"body": body, "is_active": True}
            )
            if was_created:
                created += 1
            else:
                updated += 1
        self.stdout.write(self.style.SUCCESS(
            f"SMS templates: {created} created, {updated} updated."
        ))