"""Create demo accounts, the shuttle and sample warehouse history. Safe to run repeatedly.

- Demo accounts: created or updated from EVAL_<ROLE>_USERNAME / EVAL_<ROLE>_PASSWORD.
  A role with no password env var is skipped; there is no default password.
- Shuttle: created once.
- Sample pallets/history: created only when the database has no pallets at all,
  so rerunning never duplicates or overwrites real data.
"""
import os
import random
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from rest_framework.authtoken.models import Token

from accounts.models import User
from warehouse.models import STORAGE_LOCATIONS, Operation, Pallet, Shuttle

ROLES = ["admin", "auditor", "technician"]
PRODUCTS = [
    "Basmati rice 25 kg", "Sunflower oil 15 L", "Wheat flour 10 kg", "Detergent 5 kg",
    "Bottled water 24 x 1 L", "Tea leaves 1 kg x 20", "Notebook A4 x 100", "LED bulb 9 W x 50",
]
# End-of-day occupied storage for the 8 days before today (oldest first).
DAILY_TARGETS = [5, 8, 11, 9, 13, 16, 14, 12]


class Command(BaseCommand):
    help = "Seed demo accounts, the shuttle and reproducible sample history (idempotent)."

    def handle(self, *args, **options):
        self.seed_users()
        _, created = Shuttle.objects.get_or_create(
            identifier="SH-01", defaults={"status": Shuttle.Status.IDLE, "battery_percent": 87}
        )
        self.stdout.write(f"shuttle SH-01: {'created' if created else 'exists'}")
        if Pallet.objects.exists():
            self.stdout.write("pallets exist: sample history skipped")
        else:
            self.seed_history()

    def seed_users(self):
        for role in ROLES:
            username = os.environ.get(f"EVAL_{role.upper()}_USERNAME", f"demo_{role}")
            password = os.environ.get(f"EVAL_{role.upper()}_PASSWORD")
            if not password:
                self.stderr.write(f"EVAL_{role.upper()}_PASSWORD not set: {username} skipped")
                continue
            user, created = User.objects.get_or_create(username=username)
            changed = not user.check_password(password)
            user.role = role
            user.is_active = True
            user.set_password(password)
            user.save()
            if changed:  # a new password ends old sessions, as the set-password endpoint does
                Token.objects.filter(user=user).delete()
            self.stdout.write(f"{role} {username}: {'created' if created else 'updated'}")

    @transaction.atomic
    def seed_history(self):
        """Replay a deterministic sequence of loads/unloads across the last 8 days."""
        rng = random.Random(2026)  # fixed seed: same history shape on every fresh database
        tz = timezone.get_current_timezone()
        today = timezone.localdate()
        technician = User.objects.filter(role=User.Role.TECHNICIAN).first()
        stored = {}  # location -> Pallet
        serial = 0

        def load(at):
            nonlocal serial
            serial += 1
            location = rng.choice([c for c in STORAGE_LOCATIONS if c not in stored])
            pallet = Pallet.objects.create(
                pallet_number=f"PLT-{serial:04d}", barcode=f"890{serial:010d}",
                product_name=rng.choice(PRODUCTS), quantity=rng.randint(10, 400),
                location=location, loaded_at=at, loaded_by=technician,
            )
            Operation.objects.create(kind="load", pallet=pallet, location=location, user=technician, created_at=at)
            stored[location] = pallet

        def unload(at):
            location = rng.choice(sorted(stored))
            pallet = stored.pop(location)
            pallet.status, pallet.unloaded_at, pallet.unloaded_by = Pallet.Status.UNLOADED, at, technician
            pallet.save()
            Operation.objects.create(kind="unload", pallet=pallet, location=location, user=technician, created_at=at)

        for days_ago, target in zip(range(len(DAILY_TARGETS), 0, -1), DAILY_TARGETS):
            day = today - timedelta(days=days_ago)
            start = timezone.make_aware(datetime.combine(day, time(8, 0)), tz)
            churn = rng.randint(1, 3) if stored else 0  # some movement even on flat days
            moves = ["unload"] * churn + ["load"] * churn
            gap = target - len(stored)
            moves += ["load"] * gap if gap > 0 else ["unload"] * -gap
            rng.shuffle(moves)
            for i, move in enumerate(moves):
                at = start + timedelta(minutes=30 * i + rng.randint(0, 20))
                if move == "unload" and stored:
                    unload(at)
                elif move == "load" and len(stored) < len(STORAGE_LOCATIONS):
                    load(at)
        self.stdout.write(f"sample history: {serial} pallets, {len(stored)} in stock now")
