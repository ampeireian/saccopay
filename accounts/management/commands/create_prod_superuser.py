"""Create the production super admin (prompts for phone + full_name)."""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from accounts.managers import normalize_phone


class Command(BaseCommand):
    help = "Create a SUPER_ADMIN user with phone-based login."

    def add_arguments(self, parser):
        parser.add_argument("--phone", help="Phone number, e.g. +256778212576.")
        parser.add_argument("--name", help="Full name, e.g. 'Jane Doe'.")
        parser.add_argument("--pin", help="Initial PIN (default: prompt for secure input).")

    def handle(self, *args, **opts):
        phone = opts.get("phone")
        name = opts.get("name")
        pin = opts.get("pin")

        if not phone:
            phone = input("Phone number: ").strip()
        if not name:
            name = input("Full name: ").strip()
        if not pin:
            import getpass

            while True:
                pin = getpass.getpass("PIN (4+ digits): ").strip()
                pin2 = getpass.getpass("Confirm PIN: ").strip()
                if pin != pin2:
                    self.stderr.write("PINs do not match. Try again.")
                    continue
                if len(pin) < 4:
                    self.stderr.write("PIN must be at least 4 characters.")
                    continue
                break

        try:
            phone = normalize_phone(phone)
        except Exception as exc:
            raise CommandError(f"Invalid phone: {exc}") from exc

        if User.objects.filter(phone_number=phone, sacco__isnull=True, role="SUPER_ADMIN").exists():
            raise CommandError("A super admin with this phone already exists.")

        user = User.objects.create_superuser(phone_number=phone, password=pin, full_name=name)
        self.stdout.write(self.style.SUCCESS(
            f"Super admin created: {user.full_name} · {user.phone_number} · username={user.username}"
        ))