import os
import random
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from warehouse.models import Location, Pallet, Shuttle, StockMovement

User = get_user_model()

KOLKATA_TZ = ZoneInfo("Asia/Kolkata")

PRODUCTS = [
    "CNC Spindle Bearings",
    "Servo Motor Assemblies",
    "Aluminium Extrusion Rails",
    "Hydraulic Valve Blocks",
    "Optical Proximity Sensors",
    "Industrial Power Supplies",
    "Stainless Fastener Kits",
    "PLC Control Modules",
    "Pneumatic Actuators",
    "Conveyor Roller Packs",
]

USER_SPECS = [
    ("EVAL_ADMIN_USERNAME", "EVAL_ADMIN_PASSWORD", User.Role.ADMIN),
    ("EVAL_AUDITOR_USERNAME", "EVAL_AUDITOR_PASSWORD", User.Role.AUDITOR),
    ("EVAL_TECHNICIAN_USERNAME", "EVAL_TECHNICIAN_PASSWORD", User.Role.TECHNICIAN),
]


def _validate_env_credentials() -> list[tuple[str, str, str]]:
    """Read and validate the 6 EVAL_* environment variables before any DB writes."""
    credentials: list[tuple[str, str, str]] = []
    seen_usernames: set[str] = set()

    for user_var, pass_var, role in USER_SPECS:
        username = os.environ.get(user_var, "").strip()
        password = os.environ.get(pass_var)

        if not username:
            raise CommandError(f"Missing or empty environment variable: {user_var}")
        if password is None or password == "":
            raise CommandError(f"Missing or empty environment variable: {pass_var}")
        if not (12 <= len(password) <= 128):
            raise CommandError(
                f"{pass_var} must be between 12 and 128 characters long."
            )
        if any(ch.isspace() for ch in password):
            raise CommandError(f"{pass_var} must not contain whitespace.")
        if username in seen_usernames:
            raise CommandError(
                f"Duplicate username '{username}' configured across EVAL_* variables."
            )

        seen_usernames.add(username)
        credentials.append((username, password, role))

    return credentials


def _kolkata_timestamp(day_date, hour: int, minute: int) -> datetime:
    """Return a timezone-aware datetime in Asia/Kolkata."""
    return datetime.combine(day_date, time(hour, minute), tzinfo=KOLKATA_TZ)


class Command(BaseCommand):
    help = "Seed demo locations, shuttle, evaluation users, and deterministic 7-day pallet history."

    def handle(self, *args, **options):
        credentials = _validate_env_credentials()

        with transaction.atomic():
            locations = self._seed_locations()
            shuttle = self._seed_shuttle()
            users = self._seed_users(credentials)
            technician = users[User.Role.TECHNICIAN]
            seeded_pallets = self._seed_history(locations, technician)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {len(locations)} locations, shuttle {shuttle.identifier}, "
                f"{len(users)} users, and {seeded_pallets} new SEED- pallets."
            )
        )

    def _seed_locations(self) -> list[Location]:
        locations: list[Location] = []
        for col in ("A", "B", "C", "D", "E"):
            for row in range(1, 6):
                code = f"{col}{row}"
                location, _ = Location.objects.update_or_create(
                    code=code,
                    defaults={
                        "row": row,
                        "col": col,
                        "is_transfer_point": code == "A1",
                    },
                )
                locations.append(location)
        return locations

    def _seed_shuttle(self) -> Shuttle:
        shuttle, _ = Shuttle.objects.get_or_create(
            identifier="SHUTTLE-01",
            defaults={
                "status": "idle",
                "battery_percent": 87,
            },
        )
        return shuttle

    def _seed_users(
        self, credentials: list[tuple[str, str, str]]
    ) -> dict[str, User]:
        users_by_role: dict[str, User] = {}
        for username, password, role in credentials:
            user, _ = User.objects.update_or_create(
                username=username,
                defaults={
                    "role": role,
                    "is_active": True,
                },
            )
            user.set_password(password)
            user.save(update_fields=["password"])
            users_by_role[role] = user
        return users_by_role

    def _seed_history(self, locations: list[Location], technician: User) -> int:
        if Pallet.objects.filter(pallet_number__startswith="SEED-").exists():
            return 0

        rng = random.Random(42)
        storage_locations = [loc for loc in locations if not loc.is_transfer_point]
        rng.shuffle(storage_locations)

        today = timezone.now().astimezone(KOLKATA_TZ).date()
        pallet_seq = 1

        # Current in-stock pallets (10-14) on distinct storage locations,
        # loaded across different days so end-of-day counts vary over the week.
        in_stock_count = rng.randint(10, 14)
        in_stock_day_offsets = [-6, -5, -4, -4, -3, -2, -2, -1, -1, 0, 0, -5, -3, -1][
            :in_stock_count
        ]

        for idx in range(in_stock_count):
            loc = storage_locations[idx]
            day_offset = in_stock_day_offsets[idx]
            loaded_date = today + timedelta(days=day_offset)
            loaded_at = _kolkata_timestamp(
                loaded_date,
                hour=rng.randint(8, 17),
                minute=rng.randint(0, 59),
            )
            # Ensure today's pallets are not in the future relative to now.
            now = timezone.now()
            if loaded_at > now:
                loaded_at = now - timedelta(minutes=rng.randint(15, 180))

            pallet_number = f"SEED-{pallet_seq:03d}"
            barcode = f"BC-SEED-{pallet_seq:03d}"
            pallet_seq += 1

            pallet = Pallet.objects.create(
                pallet_number=pallet_number,
                barcode=barcode,
                product_name=rng.choice(PRODUCTS),
                quantity=rng.randint(5, 80),
                location=loc,
                status=Pallet.Status.IN_STOCK,
                loaded_at=loaded_at,
                loaded_by=technician,
            )
            StockMovement.objects.create(
                pallet=pallet,
                type=StockMovement.MovementType.LOAD,
                location=loc,
                performed_by=technician,
                timestamp=loaded_at,
            )

        # Earlier pallets loaded and unloaded across the past 7 days so each day's
        # end-of-day in_stock count visibly differs.
        unloaded_schedules = [
            (-7, -6),
            (-7, -5),
            (-6, -4),
            (-6, -3),
            (-5, -5),
            (-5, -2),
            (-4, -3),
            (-4, -1),
            (-3, -2),
            (-3, -1),
            (-2, -1),
            (-1, 0),
        ]

        for load_offset, unload_offset in unloaded_schedules:
            loc = rng.choice(storage_locations)
            load_date = today + timedelta(days=load_offset)
            unload_date = today + timedelta(days=unload_offset)

            if load_offset == unload_offset:
                loaded_at = _kolkata_timestamp(load_date, rng.randint(8, 11), rng.randint(0, 59))
                unloaded_at = _kolkata_timestamp(unload_date, rng.randint(14, 18), rng.randint(0, 59))
            else:
                loaded_at = _kolkata_timestamp(load_date, rng.randint(8, 17), rng.randint(0, 59))
                unloaded_at = _kolkata_timestamp(unload_date, rng.randint(9, 17), rng.randint(0, 59))

            now = timezone.now()
            if unloaded_at > now:
                unloaded_at = now - timedelta(minutes=rng.randint(5, 60))
            if loaded_at >= unloaded_at:
                loaded_at = unloaded_at - timedelta(hours=2)

            pallet_number = f"SEED-{pallet_seq:03d}"
            barcode = f"BC-SEED-{pallet_seq:03d}"
            pallet_seq += 1

            pallet = Pallet.objects.create(
                pallet_number=pallet_number,
                barcode=barcode,
                product_name=rng.choice(PRODUCTS),
                quantity=rng.randint(5, 80),
                location=loc,
                status=Pallet.Status.UNLOADED,
                loaded_at=loaded_at,
                loaded_by=technician,
                unloaded_at=unloaded_at,
                unloaded_by=technician,
            )
            StockMovement.objects.create(
                pallet=pallet,
                type=StockMovement.MovementType.LOAD,
                location=loc,
                performed_by=technician,
                timestamp=loaded_at,
            )
            StockMovement.objects.create(
                pallet=pallet,
                type=StockMovement.MovementType.UNLOAD,
                location=loc,
                performed_by=technician,
                timestamp=unloaded_at,
            )

        return pallet_seq - 1

