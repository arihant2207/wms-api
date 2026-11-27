from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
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
