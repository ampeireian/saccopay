"""Quick test of Africa's Talking. Usage:
   python manage.py test_sms +256778212576 "Test message from SaccoPay"
"""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from saccos.models import SACCO, SmsTemplate
from sms.services import send_sms


class Command(BaseCommand):
    help = "Send a test SMS via Africa's Talking."

    def add_arguments(self, parser):
        parser.add_argument("phone")
        parser.add_argument("message", nargs="?", default="Test SMS from SaccoPay")

    def handle(self, *args, phone, message, **opts):
        sacco = SACCO.objects.first()
        if not sacco:
            raise CommandError("Create a SACCO first.")

        SmsTemplate.objects.update_or_create(
            name="_RAW_TEST",
            defaults={"body": "{body}", "is_active": True},
        )
        log = send_sms(
            sacco=sacco,
            phone=phone,
            template_name="_RAW_TEST",
            context={"body": message},
        )
        if log.status == log.Status.SENT:
            self.stdout.write(self.style.SUCCESS(f"✅ Log #{log.pk}: SENT — cost {log.cost}"))
        else:
            self.stdout.write(self.style.WARNING(f"⚠ Log #{log.pk}: {log.status}"))
            if log.error:
                self.stdout.write(self.style.WARNING(f"   error: {log.error}"))