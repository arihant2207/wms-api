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
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from .models import Location, Pallet, Shuttle, StockMovement
from .permissions import IsAdmin, IsAuditorOrAdmin, IsTechnicianOrAdmin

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


class ApiFoundationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username="admin_u",
            password="StrongPassword123!",
            role=User.Role.ADMIN,
        )
        self.auditor = User.objects.create_user(
            username="auditor_u",
            password="StrongPassword123!",
            role=User.Role.AUDITOR,
        )
        self.tech = User.objects.create_user(
            username="tech_u",
            password="StrongPassword123!",
            role=User.Role.TECHNICIAN,
        )
        for col in ("A", "B", "C", "D", "E"):
            for row in range(1, 6):
                code = f"{col}{row}"
                Location.objects.create(
                    code=code,
                    row=row,
                    col=col,
                    is_transfer_point=(code == "A1"),
                )
        self.shuttle = Shuttle.objects.create(
            identifier="SHUTTLE-01",
            status="idle",
            battery_percent=87,
        )

    def _login(self, username: str, password: str = "StrongPassword123!") -> str:
        res = self.client.post(
            "/api/auth/login/",
            {"username": username, "password": password},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        return res.json()["access"]

    def _assert_error_envelope(self, response, expected_status: int):
        self.assertEqual(response.status_code, expected_status)
        body = response.json()
        self.assertEqual(set(body.keys()), {"code", "message", "fields"})
        self.assertIsInstance(body["code"], str)
        self.assertIsInstance(body["message"], str)
        self.assertIsInstance(body["fields"], dict)
        return body

    def test_unauthenticated_requests_return_401_standard_error_body(self):
        for path in ("/api/auth/me/", "/api/locations/", "/api/shuttle/"):
            res = self.client.get(path)
            self._assert_error_envelope(res, 401)

    def test_login_success_refresh_and_me(self):
        res = self.client.post(
            "/api/auth/login/",
            {"username": "auditor_u", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        tokens = res.json()
        self.assertIn("access", tokens)
        self.assertIn("refresh", tokens)

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        me_res = self.client.get("/api/auth/me/")
        self.assertEqual(me_res.status_code, 200)
        self.assertEqual(
            me_res.json(),
            {"username": "auditor_u", "role": User.Role.AUDITOR},
        )

        refresh_res = self.client.post(
            "/api/auth/refresh/",
            {"refresh": tokens["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_res.status_code, 200)
        self.assertIn("access", refresh_res.json())

    def test_login_rejects_wrong_credentials_and_inactive_users_with_standard_error(self):
        bad_res = self.client.post(
            "/api/auth/login/",
            {"username": "tech_u", "password": "WrongPassword123!"},
            format="json",
        )
        self._assert_error_envelope(bad_res, 401)

        missing_fields_res = self.client.post("/api/auth/login/", {}, format="json")
        body = self._assert_error_envelope(missing_fields_res, 400)
        self.assertIn("username", body["fields"])
        self.assertIn("password", body["fields"])

        self.tech.is_active = False
        self.tech.save(update_fields=["is_active"])
        inactive_res = self.client.post(
            "/api/auth/login/",
            {"username": "tech_u", "password": "StrongPassword123!"},
            format="json",
        )
        self._assert_error_envelope(inactive_res, 401)

    def test_token_stops_working_after_user_deactivation(self):
        token = self._login("tech_u")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)

        self.tech.is_active = False
        self.tech.save(update_fields=["is_active"])

        res = self.client.get("/api/auth/me/")
        self._assert_error_envelope(res, 401)

    def test_permission_classes_and_403_standard_error_body(self):
        class AdminOnlyView(APIView):
            permission_classes = [IsAuthenticated, IsAdmin]

            def get(self, request):
                return Response({"ok": True})

        class TechOrAdminView(APIView):
            permission_classes = [IsAuthenticated, IsTechnicianOrAdmin]

            def get(self, request):
                return Response({"ok": True})

        class AuditorOrAdminView(APIView):
            permission_classes = [IsAuthenticated, IsAuditorOrAdmin]

            def get(self, request):
                return Response({"ok": True})

        factory = APIRequestFactory()
        cases = [
            (AdminOnlyView.as_view(), self.admin, 200),
            (AdminOnlyView.as_view(), self.auditor, 403),
            (AdminOnlyView.as_view(), self.tech, 403),
            (TechOrAdminView.as_view(), self.admin, 200),
            (TechOrAdminView.as_view(), self.tech, 200),
            (TechOrAdminView.as_view(), self.auditor, 403),
            (AuditorOrAdminView.as_view(), self.admin, 200),
            (AuditorOrAdminView.as_view(), self.auditor, 200),
            (AuditorOrAdminView.as_view(), self.tech, 403),
        ]
        for view_fn, user, expected_status in cases:
            req = factory.get("/api/test-perm/")
            force_authenticate(req, user=user)
            res = view_fn(req)
            self.assertEqual(res.status_code, expected_status)
            if expected_status == 403:
                self.assertEqual(set(res.data.keys()), {"code", "message", "fields"})

    def test_locations_payload_ordering_states_unloaded_and_query_count(self):
        loc_b2 = Location.objects.get(code="B2")
        loc_c3 = Location.objects.get(code="C3")
        in_stock_pallet = Pallet.objects.create(
            pallet_number="PLT-100",
            barcode="BC-100",
            product_name="Bearings",
            quantity=25,
            location=loc_b2,
            status=Pallet.Status.IN_STOCK,
            loaded_by=self.tech,
        )
        Pallet.objects.create(
            pallet_number="PLT-099",
            barcode="BC-099",
            product_name="Old Sensors",
            quantity=10,
            location=loc_c3,
            status=Pallet.Status.UNLOADED,
            loaded_by=self.tech,
            unloaded_at=timezone.now(),
            unloaded_by=self.tech,
        )

        token = self._login("tech_u")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        with self.assertNumQueries(3):
            res = self.client.get("/api/locations/")

        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("server_time", data)
        locations = data["locations"]
        self.assertEqual(len(locations), 25)

        expected_codes = [
            f"{col}{row}" for row in range(1, 6) for col in ("A", "B", "C", "D", "E")
        ]
        self.assertEqual([loc["code"] for loc in locations], expected_codes)

        by_code = {loc["code"]: loc for loc in locations}
        self.assertEqual(by_code["A1"]["state"], "transfer")
        self.assertTrue(by_code["A1"]["is_transfer_point"])
        self.assertIsNone(by_code["A1"]["pallet"])

        self.assertEqual(by_code["B2"]["state"], "occupied")
        self.assertEqual(
            set(by_code["B2"]["pallet"].keys()),
            {"id", "pallet_number", "barcode", "product_name", "quantity", "loaded_at"},
        )
        self.assertEqual(by_code["B2"]["pallet"]["id"], in_stock_pallet.id)
        self.assertEqual(by_code["B2"]["pallet"]["pallet_number"], "PLT-100")

        self.assertEqual(by_code["C3"]["state"], "free")
        self.assertIsNone(by_code["C3"]["pallet"])

    def test_shuttle_readable_by_all_roles(self):
        for username in ("admin_u", "auditor_u", "tech_u"):
            token = self._login(username)
            self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
            res = self.client.get("/api/shuttle/")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(
                res.json(),
                {"identifier": "SHUTTLE-01", "status": "idle", "battery_percent": 87},
            )

    def test_schema_and_docs_endpoints(self):
        schema_res = self.client.get("/api/schema/")
        self.assertEqual(schema_res.status_code, 200)
        docs_res = self.client.get("/api/docs/")
        self.assertEqual(docs_res.status_code, 200)

    @override_settings(CORS_ALLOWED_ORIGINS=["http://localhost:5173"])
    def test_cors_allows_configured_origin_and_authorization_header(self):
        res = self.client.options(
            "/api/locations/",
            HTTP_ORIGIN="http://localhost:5173",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.headers.get("Access-Control-Allow-Origin"),
            "http://localhost:5173",
        )
        allow_headers = res.headers.get("Access-Control-Allow-Headers", "").lower()
        self.assertIn("authorization", allow_headers)
