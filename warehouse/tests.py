import os
from datetime import datetime, time, timedelta
from io import StringIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Location, Pallet, Shuttle, StockMovement

User = get_user_model()


class HealthEndpointTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_health_returns_ok_without_authentication(self):
        response = self.client.get("/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})


class UserModelTests(TestCase):
    def test_user_roles_and_default(self):
        tech = User.objects.create_user(username="tech1", password="strongpassword12")
        admin = User.objects.create_user(
            username="admin1",
            password="strongpassword12",
            role=User.Role.ADMIN,
        )
        auditor = User.objects.create_user(
            username="auditor1",
            password="strongpassword12",
            role=User.Role.AUDITOR,
        )
        self.assertEqual(tech.role, User.Role.TECHNICIAN)
        self.assertEqual(admin.role, User.Role.ADMIN)
        self.assertEqual(auditor.role, User.Role.AUDITOR)

    def test_password_minimum_length_is_12(self):
        with self.assertRaises(ValidationError):
            validate_password("short11char")
        validate_password("valid12chars!")


class WarehouseConstraintTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tech_user",
            password="strongpassword12",
            role=User.Role.TECHNICIAN,
        )
        self.loc_b1 = Location.objects.create(
            code="B1", row=1, col="B", is_transfer_point=False
        )
        self.loc_b2 = Location.objects.create(
            code="B2", row=2, col="B", is_transfer_point=False
        )

    def test_location_code_must_be_unique(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Location.objects.create(code="B1", row=1, col="B")

    def test_only_one_in_stock_pallet_per_location(self):
        Pallet.objects.create(
            pallet_number="PLT-001",
            barcode="BC-001",
            product_name="Widgets",
            quantity=10,
            location=self.loc_b1,
            status=Pallet.Status.IN_STOCK,
            loaded_by=self.user,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Pallet.objects.create(
                    pallet_number="PLT-002",
                    barcode="BC-002",
                    product_name="Gadgets",
                    quantity=5,
                    location=self.loc_b1,
                    status=Pallet.Status.IN_STOCK,
                    loaded_by=self.user,
                )

    def test_unloaded_pallet_does_not_block_location(self):
        Pallet.objects.create(
            pallet_number="PLT-001",
            barcode="BC-001",
            product_name="Widgets",
            quantity=10,
            location=self.loc_b1,
            status=Pallet.Status.UNLOADED,
            loaded_by=self.user,
            unloaded_at=timezone.now(),
            unloaded_by=self.user,
        )
        second = Pallet.objects.create(
            pallet_number="PLT-002",
            barcode="BC-002",
            product_name="Gadgets",
            quantity=5,
            location=self.loc_b1,
            status=Pallet.Status.IN_STOCK,
            loaded_by=self.user,
        )
        self.assertEqual(second.status, Pallet.Status.IN_STOCK)

    def test_pallet_number_unique_among_in_stock_pallets(self):
        Pallet.objects.create(
            pallet_number="PLT-001",
            barcode="BC-001",
            product_name="Widgets",
            quantity=10,
            location=self.loc_b1,
            status=Pallet.Status.IN_STOCK,
            loaded_by=self.user,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Pallet.objects.create(
                    pallet_number="PLT-001",
                    barcode="BC-002",
                    product_name="Gadgets",
                    quantity=5,
                    location=self.loc_b2,
                    status=Pallet.Status.IN_STOCK,
                    loaded_by=self.user,
                )

    def test_pallet_number_can_be_reused_after_unload(self):
        Pallet.objects.create(
            pallet_number="PLT-001",
            barcode="BC-001",
            product_name="Widgets",
            quantity=10,
            location=self.loc_b1,
            status=Pallet.Status.UNLOADED,
            loaded_by=self.user,
            unloaded_at=timezone.now(),
            unloaded_by=self.user,
        )
        returned = Pallet.objects.create(
            pallet_number="PLT-001",
            barcode="BC-002",
            product_name="Widgets",
            quantity=8,
            location=self.loc_b2,
            status=Pallet.Status.IN_STOCK,
            loaded_by=self.user,
        )
        self.assertEqual(returned.pallet_number, "PLT-001")

    def test_barcode_unique_among_in_stock_pallets(self):
        Pallet.objects.create(
            pallet_number="PLT-001",
            barcode="BC-001",
            product_name="Widgets",
            quantity=10,
            location=self.loc_b1,
            status=Pallet.Status.IN_STOCK,
            loaded_by=self.user,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Pallet.objects.create(
                    pallet_number="PLT-002",
                    barcode="BC-001",
                    product_name="Gadgets",
                    quantity=5,
                    location=self.loc_b2,
                    status=Pallet.Status.IN_STOCK,
                    loaded_by=self.user,
                )

    def test_barcode_can_be_reused_after_unload(self):
        Pallet.objects.create(
            pallet_number="PLT-001",
            barcode="BC-001",
            product_name="Widgets",
            quantity=10,
            location=self.loc_b1,
            status=Pallet.Status.UNLOADED,
            loaded_by=self.user,
            unloaded_at=timezone.now(),
            unloaded_by=self.user,
        )
        returned = Pallet.objects.create(
            pallet_number="PLT-002",
            barcode="BC-001",
            product_name="Widgets",
            quantity=8,
            location=self.loc_b2,
            status=Pallet.Status.IN_STOCK,
            loaded_by=self.user,
        )
        self.assertEqual(returned.barcode, "BC-001")

    def test_pallet_quantity_must_be_greater_than_zero(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Pallet.objects.create(
                    pallet_number="PLT-001",
                    barcode="BC-001",
                    product_name="Widgets",
                    quantity=0,
                    location=self.loc_b1,
                    status=Pallet.Status.IN_STOCK,
                    loaded_by=self.user,
                )

    def test_stock_movement_and_shuttle_creation(self):
        pallet = Pallet.objects.create(
            pallet_number="PLT-010",
            barcode="BC-010",
            product_name="Bolts",
            quantity=100,
            location=self.loc_b1,
            status=Pallet.Status.IN_STOCK,
            loaded_by=self.user,
        )
        movement = StockMovement.objects.create(
            pallet=pallet,
            type=StockMovement.MovementType.LOAD,
            location=self.loc_b1,
            performed_by=self.user,
        )
        shuttle = Shuttle.objects.create(
            identifier="SH-01",
            status="idle",
            battery_percent=95,
        )
        self.assertEqual(movement.type, StockMovement.MovementType.LOAD)
        self.assertEqual(shuttle.battery_percent, 95)


class SeedDemoTests(TestCase):
    def _valid_env(self):
        return {
            "EVAL_ADMIN_USERNAME": "eval_admin",
            "EVAL_ADMIN_PASSWORD": "AdminTestPass123!",
            "EVAL_AUDITOR_USERNAME": "eval_auditor",
            "EVAL_AUDITOR_PASSWORD": "AuditorTestPass123!",
            "EVAL_TECHNICIAN_USERNAME": "eval_tech",
            "EVAL_TECHNICIAN_PASSWORD": "TechTestPass123!",
        }

    def test_seed_creates_users_locations_shuttle_and_history(self):
        with patch.dict(os.environ, self._valid_env(), clear=False):
            call_command("seed_demo", stdout=StringIO())

        admin = User.objects.get(username="eval_admin")
        auditor = User.objects.get(username="eval_auditor")
        tech = User.objects.get(username="eval_tech")
        self.assertEqual(admin.role, User.Role.ADMIN)
        self.assertEqual(auditor.role, User.Role.AUDITOR)
        self.assertEqual(tech.role, User.Role.TECHNICIAN)
        self.assertTrue(admin.check_password("AdminTestPass123!"))
        self.assertTrue(auditor.check_password("AuditorTestPass123!"))
        self.assertTrue(tech.check_password("TechTestPass123!"))

        self.assertEqual(Location.objects.count(), 25)
        self.assertTrue(Location.objects.get(code="A1").is_transfer_point)
        self.assertEqual(Location.objects.filter(is_transfer_point=False).count(), 24)

        shuttle = Shuttle.objects.get(identifier="SHUTTLE-01")
        self.assertEqual(shuttle.status, "idle")
        self.assertEqual(shuttle.battery_percent, 87)

        in_stock = Pallet.objects.filter(status=Pallet.Status.IN_STOCK)
        self.assertGreaterEqual(in_stock.count(), 10)
        self.assertLessEqual(in_stock.count(), 14)
        self.assertEqual(
            in_stock.values("location_id").distinct().count(), in_stock.count()
        )
        self.assertTrue(
            all(p.pallet_number.startswith("SEED-") for p in Pallet.objects.all())
        )
        self.assertTrue(
            all(m.performed_by_id == tech.id for m in StockMovement.objects.all())
        )

    def test_seed_is_idempotent_and_refreshes_passwords(self):
        env = self._valid_env()
        with patch.dict(os.environ, env, clear=False):
            call_command("seed_demo", stdout=StringIO())

        first_counts = (
            User.objects.count(),
            Location.objects.count(),
            Shuttle.objects.count(),
            Pallet.objects.count(),
            StockMovement.objects.count(),
        )

        # Add a non-demo pallet to verify it is never deleted
        other_loc = Location.objects.filter(is_transfer_point=False, pallets__isnull=True).first()
        tech = User.objects.get(username="eval_tech")
        Pallet.objects.create(
            pallet_number="LIVE-001",
            barcode="BC-LIVE-001",
            product_name="Live Item",
            quantity=3,
            location=other_loc,
            status=Pallet.Status.IN_STOCK,
            loaded_by=tech,
        )

        env["EVAL_ADMIN_PASSWORD"] = "NewAdminPass123!"
        with patch.dict(os.environ, env, clear=False):
            call_command("seed_demo", stdout=StringIO())

        second_counts = (
            User.objects.count(),
            Location.objects.count(),
            Shuttle.objects.count(),
            Pallet.objects.filter(pallet_number__startswith="SEED-").count(),
            StockMovement.objects.count(),
        )
        self.assertEqual(first_counts, second_counts)
        self.assertTrue(Pallet.objects.filter(pallet_number="LIVE-001").exists())
        self.assertTrue(
            User.objects.get(username="eval_admin").check_password("NewAdminPass123!")
        )

    def test_missing_or_invalid_env_vars_fail_cleanly_without_db_writes(self):
        base_env = self._valid_env()
        for missing_key in base_env:
            env = {k: v for k, v in base_env.items() if k != missing_key}
            with patch.dict(os.environ, env, clear=True):
                with self.assertRaises(CommandError):
                    call_command("seed_demo", stdout=StringIO())
            self.assertEqual(User.objects.count(), 0)
            self.assertEqual(Location.objects.count(), 0)
            self.assertEqual(Shuttle.objects.count(), 0)
            self.assertEqual(Pallet.objects.count(), 0)

        for bad_password in ("short11char", "a" * 129, "has space 1234"):
            env = dict(base_env)
            env["EVAL_TECHNICIAN_PASSWORD"] = bad_password
            with patch.dict(os.environ, env, clear=True):
                with self.assertRaises(CommandError):
                    call_command("seed_demo", stdout=StringIO())
            self.assertEqual(User.objects.count(), 0)
            self.assertEqual(Location.objects.count(), 0)

    def test_seven_day_end_of_day_counts_are_not_all_equal(self):
        with patch.dict(os.environ, self._valid_env(), clear=False):
            call_command("seed_demo", stdout=StringIO())

        kolkata_tz = ZoneInfo("Asia/Kolkata")
        today = timezone.now().astimezone(kolkata_tz).date()
        eod_counts = []
        for offset in range(-6, 1):
            day = today + timedelta(days=offset)
            eod = datetime.combine(day, time(23, 59, 59, 999999), tzinfo=kolkata_tz)
            count = (
                Pallet.objects.filter(loaded_at__lte=eod)
                .exclude(unloaded_at__lte=eod)
                .count()
            )
            eod_counts.append(count)

        self.assertGreater(len(set(eod_counts)), 1, f"Expected varying EOD counts, got {eod_counts}")
