from datetime import timedelta
from decimal import Decimal
from getpass import getpass
import os
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from workspaces.models import Customer, Invoice, Membership, Workspace


class Command(BaseCommand):
    help = "Create two local demo workspaces and three accounts. Existing accounts are never reset."

    def add_arguments(self, parser):
        parser.add_argument("--non-interactive", action="store_true")

    @transaction.atomic
    def handle(self, *args, **opts):
        password = os.getenv("ORBIT_DEMO_PASSWORD")
        if not password and not opts["non_interactive"]:
            password = getpass("Choose a password for new demo users: ")
        if not password or len(password) < 8:
            raise CommandError("Set ORBIT_DEMO_PASSWORD (at least 8 characters) or enter it when prompted.")
        user_model = get_user_model()
        users = {}
        for name in ["demo-owner", "demo-editor", "demo-viewer"]:
            user, created = user_model.objects.get_or_create(username=name)
            if created:
                user.set_password(password)
                user.save(update_fields=["password"])
            users[name] = user
        for slug, name, prefix, companies in [
            ("northstar", "Northstar Studio", "NS", ["Aster Works", "Horizon Labs", "Juniper Goods", "Frame and Field"]),
            ("blueprint", "Blueprint Supply", "BP", ["Morrow Retail", "Tidal Ware", "Springlot"]),
        ]:
            workspace, created = Workspace.objects.get_or_create(slug=slug, defaults={"name": name})
            if not created and not workspace.memberships.filter(user=users["demo-owner"], role="owner").exists():
                raise CommandError(f"Workspace slug '{slug}' already belongs to another owner.")
            Membership.objects.get_or_create(workspace=workspace, user=users["demo-owner"], defaults={"role": "owner"})
            if slug == "northstar":
                for role in ("editor", "viewer"):
                    Membership.objects.get_or_create(workspace=workspace, user=users[f"demo-{role}"], defaults={"role": role})
            for i, company in enumerate(companies):
                customer, _ = Customer.objects.get_or_create(workspace=workspace, email=f"hello{i}@{slug}.example", defaults={"company": company})
                Invoice.objects.get_or_create(
                    workspace=workspace, reference=f"{prefix}-{350+i}",
                    defaults={"customer": customer, "amount": Decimal("12000") + i * 8750, "status": ("paid", "sent", "draft")[i % 3], "due_on": timezone.localdate() + timedelta(days=7 * (i+1))},
                )
        self.stdout.write(self.style.SUCCESS("Ready: demo-owner (both workspaces), demo-editor and demo-viewer (Northstar only)."))
