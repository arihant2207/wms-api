import os
import threading
import unittest
from datetime import datetime, time, timedelta
from io import StringIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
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
        cache.clear()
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


class StockOperationsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username="admin_op",
            password="StrongPassword123!",
            role=User.Role.ADMIN,
        )
        self.auditor = User.objects.create_user(
            username="auditor_op",
            password="StrongPassword123!",
            role=User.Role.AUDITOR,
        )
        self.tech = User.objects.create_user(
            username="tech_op",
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

    def _auth(self, username: str):
        res = self.client.post(
            "/api/auth/login/",
            {"username": username, "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.json()['access']}")

    def _assert_error(self, res, status_code: int, code: str, field: str | None = None):
        self.assertEqual(res.status_code, status_code)
        body = res.json()
        self.assertEqual(set(body.keys()), {"code", "message", "fields"})
        self.assertEqual(body["code"], code)
        if field is not None:
            self.assertIn(field, body["fields"])
        return body

    def test_unauthenticated_and_auditor_permissions(self):
        res_load = self.client.post("/api/pallets/load/", {}, format="json")
        self._assert_error(res_load, 401, "not_authenticated")

        res_unload = self.client.post("/api/locations/B1/unload/", {}, format="json")
        self._assert_error(res_unload, 401, "not_authenticated")

        self._auth("auditor_op")
        res_load = self.client.post("/api/pallets/load/", {}, format="json")
        self._assert_error(res_load, 403, "permission_denied")

        res_unload = self.client.post("/api/locations/B1/unload/", {}, format="json")
        self._assert_error(res_unload, 403, "permission_denied")

    def test_load_and_unload_success_normalisation_movements_and_reload(self):
        self._auth("tech_op")

        load_res = self.client.post(
            "/api/pallets/load/",
            {
                "pallet_number": "  PLT-200  ",
                "barcode": "  BC-200 ",
                "product_name": "  Servo Drive ",
                "quantity": 12,
                "location_code": " b2 ",
            },
            format="json",
        )
        self.assertEqual(load_res.status_code, 201)
        data = load_res.json()
        self.assertEqual(data["pallet"]["pallet_number"], "PLT-200")
        self.assertEqual(data["pallet"]["barcode"], "BC-200")
        self.assertEqual(data["pallet"]["product_name"], "Servo Drive")
        self.assertEqual(data["pallet"]["quantity"], 12)
        self.assertEqual(data["pallet"]["status"], Pallet.Status.IN_STOCK)
        self.assertEqual(data["location"]["code"], "B2")

        pallet = Pallet.objects.get(id=data["pallet"]["id"])
        self.assertEqual(pallet.loaded_by, self.tech)
        self.assertEqual(
            StockMovement.objects.filter(
                pallet=pallet,
                type=StockMovement.MovementType.LOAD,
                performed_by=self.tech,
            ).count(),
            1,
        )

        # Unload with lowercase code
        unload_res = self.client.post("/api/locations/b2/unload/", {}, format="json")
        self.assertEqual(unload_res.status_code, 200)
        u_data = unload_res.json()
        self.assertEqual(u_data["pallet"]["status"], Pallet.Status.UNLOADED)
        self.assertIsNotNone(u_data["pallet"]["unloaded_at"])
        self.assertEqual(u_data["location"]["code"], "B2")

        pallet.refresh_from_db()
        self.assertEqual(pallet.unloaded_by, self.tech)
        self.assertEqual(
            StockMovement.objects.filter(
                pallet=pallet,
                type=StockMovement.MovementType.UNLOAD,
                performed_by=self.tech,
            ).count(),
            1,
        )

        # Reloading same pallet_number and barcode after unload is allowed (e.g. by admin)
        self._auth("admin_op")
        reload_res = self.client.post(
            "/api/pallets/load/",
            {
                "pallet_number": "PLT-200",
                "barcode": "BC-200",
                "product_name": "Servo Drive",
                "quantity": 8,
                "location_code": "B2",
            },
            format="json",
        )
        self.assertEqual(reload_res.status_code, 201)
        self.assertEqual(Pallet.objects.filter(pallet_number="PLT-200").count(), 2)

    def test_load_validation_failures_and_order(self):
        self._auth("tech_op")

        # Required fields
        res = self.client.post("/api/pallets/load/", {}, format="json")
        body = self._assert_error(res, 400, "invalid", "pallet_number")
        for f in ("barcode", "product_name", "quantity", "location_code"):
            self.assertIn(f, body["fields"])

        # Max lengths
        res = self.client.post(
            "/api/pallets/load/",
            {
                "pallet_number": "P" * 51,
                "barcode": "B" * 65,
                "product_name": "N" * 121,
                "quantity": 1,
                "location_code": "B1",
            },
            format="json",
        )
        body = self._assert_error(res, 400, "invalid", "pallet_number")
        self.assertIn("barcode", body["fields"])
        self.assertIn("product_name", body["fields"])

        # Quantity bounds
        for bad_qty in (0, -5, 1_000_001, "abc"):
            res = self.client.post(
                "/api/pallets/load/",
                {
                    "pallet_number": "PLT-Q",
                    "barcode": "BC-Q",
                    "product_name": "Item",
                    "quantity": bad_qty,
                    "location_code": "B1",
                },
                format="json",
            )
            self._assert_error(res, 400, "invalid", "quantity")

        # Location does not exist
        res = self.client.post(
            "/api/pallets/load/",
            {
                "pallet_number": "PLT-X",
                "barcode": "BC-X",
                "product_name": "Item",
                "quantity": 1,
                "location_code": "Z9",
            },
            format="json",
        )
        self._assert_error(res, 404, "location_not_found", "location_code")

        # A1 transfer point rejected
        res = self.client.post(
            "/api/pallets/load/",
            {
                "pallet_number": "PLT-A1",
                "barcode": "BC-A1",
                "product_name": "Item",
                "quantity": 1,
                "location_code": "A1",
            },
            format="json",
        )
        self._assert_error(res, 400, "transfer_point_not_storage", "location_code")

        # Seed one occupied location B1
        ok = self.client.post(
            "/api/pallets/load/",
            {
                "pallet_number": "PLT-1",
                "barcode": "BC-1",
                "product_name": "Item",
                "quantity": 5,
                "location_code": "B1",
            },
            format="json",
        )
        self.assertEqual(ok.status_code, 201)

        # Occupied location -> 409 location_occupied
        res = self.client.post(
            "/api/pallets/load/",
            {
                "pallet_number": "PLT-2",
                "barcode": "BC-2",
                "product_name": "Item",
                "quantity": 5,
                "location_code": "B1",
            },
            format="json",
        )
        self._assert_error(res, 409, "location_occupied", "location_code")

        # Duplicate pallet_number -> 409 pallet_number_in_use
        res = self.client.post(
            "/api/pallets/load/",
            {
                "pallet_number": "PLT-1",
                "barcode": "BC-2",
                "product_name": "Item",
                "quantity": 5,
                "location_code": "B2",
            },
            format="json",
        )
        self._assert_error(res, 409, "pallet_number_in_use", "pallet_number")

        # Duplicate barcode -> 409 barcode_in_use
        res = self.client.post(
            "/api/pallets/load/",
            {
                "pallet_number": "PLT-2",
                "barcode": "BC-1",
                "product_name": "Item",
                "quantity": 5,
                "location_code": "B2",
            },
            format="json",
        )
        self._assert_error(res, 409, "barcode_in_use", "barcode")

    def test_unload_validation_failures(self):
        self._auth("tech_op")

        res = self.client.post("/api/locations/Z9/unload/", {}, format="json")
        self._assert_error(res, 404, "location_not_found", "code")

        res = self.client.post("/api/locations/A1/unload/", {}, format="json")
        self._assert_error(res, 400, "transfer_point_not_storage", "code")

        res = self.client.post("/api/locations/B1/unload/", {}, format="json")
        self._assert_error(res, 409, "location_empty", "code")

    def test_atomicity_rolls_back_pallet_when_movement_fails(self):
        self._auth("tech_op")
        with patch(
            "warehouse.views.StockMovement.objects.create",
            side_effect=RuntimeError("boom"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    "/api/pallets/load/",
                    {
                        "pallet_number": "PLT-ATOM",
                        "barcode": "BC-ATOM",
                        "product_name": "Item",
                        "quantity": 2,
                        "location_code": "B3",
                    },
                    format="json",
                )
        self.assertEqual(Pallet.objects.count(), 0)
        self.assertEqual(StockMovement.objects.count(), 0)

    def test_race_condition_falls_back_to_integrity_error_409(self):
        self._auth("tech_op")
        loc_b4 = Location.objects.get(code="B4")
        Pallet.objects.create(
            pallet_number="PLT-EXISTING",
            barcode="BC-EXISTING",
            product_name="Existing",
            quantity=4,
            location=loc_b4,
            status=Pallet.Status.IN_STOCK,
            loaded_by=self.tech,
        )

        with patch("warehouse.views._is_location_occupied", return_value=False):
            res = self.client.post(
                "/api/pallets/load/",
                {
                    "pallet_number": "PLT-RACE",
                    "barcode": "BC-RACE",
                    "product_name": "Race Item",
                    "quantity": 7,
                    "location_code": "B4",
                },
                format="json",
            )

        self._assert_error(res, 409, "location_occupied", "location_code")
        self.assertEqual(Pallet.objects.count(), 1)
        self.assertEqual(StockMovement.objects.count(), 0)

    @unittest.skipUnless(
        os.environ.get("DATABASE_URL", "").startswith("postgres"),
        "Threaded concurrency test requires Postgres DATABASE_URL",
    )
    def test_postgres_concurrent_loads_only_one_succeeds(self):
        results: list[int] = []
        barrier = threading.Barrier(2)

        def worker(idx: int):
            client = APIClient()
            login_res = client.post(
                "/api/auth/login/",
                {"username": "tech_op", "password": "StrongPassword123!"},
                format="json",
            )
            client.credentials(
                HTTP_AUTHORIZATION=f"Bearer {login_res.json()['access']}"
            )
            barrier.wait()
            res = client.post(
                "/api/pallets/load/",
                {
                    "pallet_number": f"PLT-CONC-{idx}",
                    "barcode": f"BC-CONC-{idx}",
                    "product_name": "Concurrent",
                    "quantity": 1,
                    "location_code": "C1",
                },
                format="json",
            )
            results.append(res.status_code)

        threads = [threading.Thread(target=worker, args=(i,)) for i in (1, 2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(sorted(results), [201, 409])


class DashboardTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username="dash_admin",
            password="StrongPassword123!",
            role=User.Role.ADMIN,
        )
        self.auditor = User.objects.create_user(
            username="dash_auditor",
            password="StrongPassword123!",
            role=User.Role.AUDITOR,
        )
        self.tech = User.objects.create_user(
            username="dash_tech",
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

    def _auth(self, username: str):
        res = self.client.post(
            "/api/auth/login/",
            {"username": username, "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.json()['access']}")

    def test_dashboard_auth_and_role_permissions(self):
        endpoints = (
            "/api/dashboard/summary/",
            "/api/dashboard/occupancy-history/",
            "/api/dashboard/inventory/",
            "/api/dashboard/activity/",
        )
        for url in endpoints:
            self.assertEqual(self.client.get(url).status_code, 401)

        self._auth("dash_tech")
        for url in endpoints:
            self.assertEqual(self.client.get(url).status_code, 403)

        for username in ("dash_auditor", "dash_admin"):
            self._auth(username)
            for url in endpoints:
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_summary_metrics(self):
        loc_b1 = Location.objects.get(code="B1")
        loc_b2 = Location.objects.get(code="B2")
        Pallet.objects.create(
            pallet_number="PLT-S1",
            barcode="BC-S1",
            product_name="P1",
            quantity=15,
            location=loc_b1,
            status=Pallet.Status.IN_STOCK,
            loaded_by=self.tech,
        )
        Pallet.objects.create(
            pallet_number="PLT-S2",
            barcode="BC-S2",
            product_name="P2",
            quantity=25,
            location=loc_b2,
            status=Pallet.Status.IN_STOCK,
            loaded_by=self.tech,
        )

        self._auth("dash_auditor")
        res = self.client.get("/api/dashboard/summary/")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["storage_locations"], 24)
        self.assertEqual(data["occupied"], 2)
        self.assertEqual(data["free"], 22)
        self.assertEqual(data["in_stock_pallets"], 2)
        self.assertEqual(data["total_quantity_in_stock"], 40)
        self.assertIn("generated_at", data)

    def test_occupancy_history_fixture_math_validation_and_query_count(self):
        kolkata = ZoneInfo("Asia/Kolkata")
        today = timezone.now().astimezone(kolkata).date()
        day_minus_2 = today - timedelta(days=2)
        day_minus_1 = today - timedelta(days=1)

        loc_b1 = Location.objects.get(code="B1")
        loc_b2 = Location.objects.get(code="B2")
        loc_c1 = Location.objects.get(code="C1")
        loc_c2 = Location.objects.get(code="C2")

        # Pallet A: loaded day -2, still in stock
        Pallet.objects.create(
            pallet_number="PLT-A",
            barcode="BC-A",
            product_name="A",
            quantity=10,
            location=loc_b1,
            status=Pallet.Status.IN_STOCK,
            loaded_at=datetime.combine(day_minus_2, time(10, 0), tzinfo=kolkata),
            loaded_by=self.tech,
        )
        # Pallet B: loaded & unloaded same day (day -2) -> 0 at EOD(day -2)
        Pallet.objects.create(
            pallet_number="PLT-B",
            barcode="BC-B",
            product_name="B",
            quantity=10,
            location=loc_b2,
            status=Pallet.Status.UNLOADED,
            loaded_at=datetime.combine(day_minus_2, time(9, 0), tzinfo=kolkata),
            loaded_by=self.tech,
            unloaded_at=datetime.combine(day_minus_2, time(18, 0), tzinfo=kolkata),
            unloaded_by=self.tech,
        )
        # Pallet C: loaded day -2 22:00 IST, unloaded day -1 02:00 IST (spans midnight)
        Pallet.objects.create(
            pallet_number="PLT-C",
            barcode="BC-C",
            product_name="C",
            quantity=10,
            location=loc_c1,
            status=Pallet.Status.UNLOADED,
            loaded_at=datetime.combine(day_minus_2, time(22, 0), tzinfo=kolkata),
            loaded_by=self.tech,
            unloaded_at=datetime.combine(day_minus_1, time(2, 0), tzinfo=kolkata),
            unloaded_by=self.tech,
        )
        # Pallet D: loaded today, in stock
        Pallet.objects.create(
            pallet_number="PLT-D",
            barcode="BC-D",
            product_name="D",
            quantity=10,
            location=loc_c2,
            status=Pallet.Status.IN_STOCK,
            loaded_at=timezone.now() - timedelta(minutes=10),
            loaded_by=self.tech,
        )

        self._auth("dash_auditor")

        for bad_days in ("0", "32", "abc"):
            bad_res = self.client.get(f"/api/dashboard/occupancy-history/?days={bad_days}")
            self.assertEqual(bad_res.status_code, 400)
            self.assertEqual(set(bad_res.json().keys()), {"code", "message", "fields"})

        with self.assertNumQueries(4):
            res = self.client.get("/api/dashboard/occupancy-history/?days=3")

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertIn("definition", body)
        self.assertIsInstance(body["definition"], str)
        history = body["history"]
        self.assertEqual(len(history), 3)

        self.assertEqual(
            history[0],
            {"date": day_minus_2.isoformat(), "occupied": 2, "free": 22, "basis": "end_of_day"},
        )
        self.assertEqual(
            history[1],
            {"date": day_minus_1.isoformat(), "occupied": 1, "free": 23, "basis": "end_of_day"},
        )
        self.assertEqual(
            history[2],
            {"date": today.isoformat(), "occupied": 2, "free": 22, "basis": "live"},
        )

    def test_inventory_ordering_and_pagination(self):
        for code, num in (("C2", "PLT-3"), ("A2", "PLT-1"), ("B1", "PLT-2")):
            Pallet.objects.create(
                pallet_number=num,
                barcode=f"BC-{num}",
                product_name="Prod",
                quantity=5,
                location=Location.objects.get(code=code),
                status=Pallet.Status.IN_STOCK,
                loaded_by=self.tech,
            )

        self._auth("dash_auditor")
        res = self.client.get("/api/dashboard/inventory/?limit=2&offset=1")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["count"], 3)
        self.assertEqual([r["location"] for r in data["results"]], ["A2", "C2"])
        self.assertEqual(data["results"][0]["loaded_by"], "dash_tech")

    def test_activity_ordering_and_limit(self):
        loc_b1 = Location.objects.get(code="B1")
        p = Pallet.objects.create(
            pallet_number="PLT-ACT",
            barcode="BC-ACT",
            product_name="Act",
            quantity=1,
            location=loc_b1,
            status=Pallet.Status.UNLOADED,
            loaded_by=self.tech,
            unloaded_by=self.tech,
        )
        t0 = timezone.now() - timedelta(hours=2)
        t1 = timezone.now() - timedelta(hours=1)
        t2 = timezone.now()
        StockMovement.objects.create(
            pallet=p, type="load", location=loc_b1, performed_by=self.tech, timestamp=t0
        )
        StockMovement.objects.create(
            pallet=p, type="unload", location=loc_b1, performed_by=self.tech, timestamp=t1
        )
        StockMovement.objects.create(
            pallet=p, type="load", location=loc_b1, performed_by=self.admin, timestamp=t2
        )

        self._auth("dash_auditor")
        self.assertEqual(
            self.client.get("/api/dashboard/activity/?limit=101").status_code, 400
        )
        res = self.client.get("/api/dashboard/activity/?limit=2")
        self.assertEqual(res.status_code, 200)
        results = res.json()["results"]
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["performed_by"], "dash_admin")
        self.assertEqual(results[1]["type"], "unload")


class UserManagementTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username="um_admin",
            password="StrongPassword123!",
            role=User.Role.ADMIN,
        )
        self.auditor = User.objects.create_user(
            username="um_auditor",
            password="StrongPassword123!",
            role=User.Role.AUDITOR,
        )
        self.tech = User.objects.create_user(
            username="um_tech",
            password="StrongPassword123!",
            role=User.Role.TECHNICIAN,
        )

    def _auth(self, username: str, password: str = "StrongPassword123!") -> str:
        res = self.client.post(
            "/api/auth/login/",
            {"username": username, "password": password},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        token = res.json()["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return token

    def test_permissions_on_user_endpoints(self):
        for url in ("/api/users/", f"/api/users/{self.tech.id}/"):
            self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(
            self.client.post(f"/api/users/{self.tech.id}/reset-password/", {}, format="json").status_code,
            401,
        )

        for non_admin in ("um_auditor", "um_tech"):
            self._auth(non_admin)
            self.assertEqual(self.client.get("/api/users/").status_code, 403)
            self.assertEqual(self.client.post("/api/users/", {}, format="json").status_code, 403)
            self.assertEqual(self.client.get(f"/api/users/{self.tech.id}/").status_code, 403)
            self.assertEqual(self.client.patch(f"/api/users/{self.tech.id}/", {}, format="json").status_code, 403)
            self.assertEqual(
                self.client.post(f"/api/users/{self.tech.id}/reset-password/", {}, format="json").status_code,
                403,
            )

    def test_create_user_validation_role_restriction_and_no_password_leak(self):
        self._auth("um_admin")

        # Cannot create admin
        res = self.client.post(
            "/api/users/",
            {
                "username": "new_admin",
                "password": "StrongPassword123!",
                "role": "admin",
            },
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["code"], "role_not_allowed")

        # Password validation (too short / too long)
        for bad_pw in ("short11char", "x" * 129):
            res = self.client.post(
                "/api/users/",
                {"username": "new_tech", "password": bad_pw, "role": "technician"},
                format="json",
            )
            self.assertEqual(res.status_code, 400)
            self.assertIn("password", res.json()["fields"])

        # Valid create
        ok = self.client.post(
            "/api/users/",
            {
                "username": "new_tech",
                "password": "ValidTechPassword123!",
                "role": "technician",
            },
            format="json",
        )
        self.assertEqual(ok.status_code, 201)
        self.assertNotIn("password", ok.json())
        self.assertEqual(ok.json()["role"], "technician")

        list_res = self.client.get("/api/users/")
        self.assertEqual(list_res.status_code, 200)
        for item in list_res.json():
            self.assertNotIn("password", item)

    def test_patch_delete_405_reset_password_and_safeguards(self):
        second_admin = User.objects.create_user(
            username="um_admin2",
            password="StrongPassword123!",
            role=User.Role.ADMIN,
        )
        self._auth("um_admin")

        # DELETE is 405
        del_res = self.client.delete(f"/api/users/{self.tech.id}/")
        self.assertEqual(del_res.status_code, 405)
        self.assertEqual(set(del_res.json().keys()), {"code", "message", "fields"})

        # Admin cannot deactivate self
        res = self.client.patch(
            f"/api/users/{self.admin.id}/",
            {"is_active": False},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["code"], "cannot_deactivate_self")

        # Admin cannot change own role
        res = self.client.patch(
            f"/api/users/{self.admin.id}/",
            {"role": "auditor"},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["code"], "cannot_change_own_role")

        # Admin cannot change another admin's role
        res = self.client.patch(
            f"/api/users/{second_admin.id}/",
            {"role": "technician"},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["code"], "cannot_change_admin_role")

        # Cannot promote non-admin to admin
        res = self.client.patch(
            f"/api/users/{self.tech.id}/",
            {"role": "admin"},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["code"], "role_not_allowed")

        # Reset password
        bad_reset = self.client.post(
            f"/api/users/{self.tech.id}/reset-password/",
            {"password": "short"},
            format="json",
        )
        self.assertEqual(bad_reset.status_code, 400)

        ok_reset = self.client.post(
            f"/api/users/{self.tech.id}/reset-password/",
            {"password": "BrandNewTechPassword123!"},
            format="json",
        )
        self.assertEqual(ok_reset.status_code, 204)
        self.assertTrue(
            User.objects.get(id=self.tech.id).check_password("BrandNewTechPassword123!")
        )

    def test_deactivated_user_token_stops_working(self):
        tech_client = APIClient()
        login_res = tech_client.post(
            "/api/auth/login/",
            {"username": "um_tech", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        tech_client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {login_res.json()['access']}"
        )
        self.assertEqual(tech_client.get("/api/auth/me/").status_code, 200)

        self._auth("um_admin")
        patch_res = self.client.patch(
            f"/api/users/{self.tech.id}/",
            {"is_active": False},
            format="json",
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertFalse(patch_res.json()["is_active"])

        self.assertEqual(tech_client.get("/api/auth/me/").status_code, 401)

    def test_password_reset_revokes_old_access_and_refresh_tokens(self):
        tech_client = APIClient()
        login_res = tech_client.post(
            "/api/auth/login/",
            {"username": "um_tech", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        old_access = login_res.json()["access"]
        old_refresh = login_res.json()["refresh"]

        tech_client.credentials(HTTP_AUTHORIZATION=f"Bearer {old_access}")
        self.assertEqual(tech_client.get("/api/auth/me/").status_code, 200)

        self._auth("um_admin")
        reset_res = self.client.post(
            f"/api/users/{self.tech.id}/reset-password/",
            {"password": "BrandNewTechPassword123!"},
            format="json",
        )
        self.assertEqual(reset_res.status_code, 204)

        # Old access token must be rejected
        me_res = tech_client.get("/api/auth/me/")
        self.assertEqual(me_res.status_code, 401)
        self.assertEqual(set(me_res.json().keys()), {"code", "message", "fields"})

        # Old refresh token must also be rejected
        anon_client = APIClient()
        refresh_res = anon_client.post(
            "/api/auth/refresh/",
            {"refresh": old_refresh},
            format="json",
        )
        self.assertEqual(refresh_res.status_code, 401)
        self.assertEqual(set(refresh_res.json().keys()), {"code", "message", "fields"})

        # Logging in with the new password works and issues valid tokens
        new_login = anon_client.post(
            "/api/auth/login/",
            {"username": "um_tech", "password": "BrandNewTechPassword123!"},
            format="json",
        )
        self.assertEqual(new_login.status_code, 200)
        new_tokens = new_login.json()
        anon_client.credentials(HTTP_AUTHORIZATION=f"Bearer {new_tokens['access']}")
        self.assertEqual(anon_client.get("/api/auth/me/").status_code, 200)
        new_refresh = APIClient().post(
            "/api/auth/refresh/",
            {"refresh": new_tokens["refresh"]},
            format="json",
        )
        self.assertEqual(new_refresh.status_code, 200)
        self.assertIn("access", new_refresh.json())

    def test_create_and_reset_password_rejects_leading_or_trailing_whitespace(self):
        self._auth("um_admin")
        for bad_pw in (
            " StrongPassword123!",
            "StrongPassword123! ",
            "\tStrongPassword123!",
            "StrongPassword123!\n",
        ):
            create_res = self.client.post(
                "/api/users/",
                {"username": "ws_tech", "password": bad_pw, "role": "technician"},
                format="json",
            )
            self.assertEqual(create_res.status_code, 400)
            self.assertIn("password", create_res.json()["fields"])

            reset_res = self.client.post(
                f"/api/users/{self.tech.id}/reset-password/",
                {"password": bad_pw},
                format="json",
            )
            self.assertEqual(reset_res.status_code, 400)
            self.assertIn("password", reset_res.json()["fields"])


class LoginThrottleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="throttle_tech",
            password="StrongPassword123!",
            role=User.Role.TECHNICIAN,
        )

    def test_login_throttled_at_10_per_minute_with_standard_error_and_other_endpoints_unaffected(self):
        first_tokens = None
        for idx in range(10):
            res = self.client.post(
                "/api/auth/login/",
                {"username": "throttle_tech", "password": "StrongPassword123!"},
                format="json",
            )
            self.assertEqual(res.status_code, 200, f"Login #{idx + 1} failed unexpectedly")
            if first_tokens is None:
                first_tokens = res.json()

        throttled = self.client.post(
            "/api/auth/login/",
            {"username": "throttle_tech", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(throttled.status_code, 429)
        body = throttled.json()
        self.assertEqual(set(body.keys()), {"code", "message", "fields"})
        self.assertEqual(body["code"], "throttled")
        self.assertEqual(body["fields"], {})

        # Other endpoints must not be throttled by the login scope
        self.assertEqual(self.client.get("/health/").status_code, 200)
        refresh_res = self.client.post(
            "/api/auth/refresh/",
            {"refresh": first_tokens["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_res.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {first_tokens['access']}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)

    def test_throttle_state_is_isolated_between_tests(self):
        res = self.client.post(
            "/api/auth/login/",
            {"username": "throttle_tech", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(res.status_code, 200)


class HstsSettingsTests(TestCase):
    def test_hsts_defaults_to_zero_and_can_be_enabled(self):
        from django.http import HttpResponse
        from django.middleware.security import SecurityMiddleware
        from django.test import RequestFactory
        from wms.settings import _env_int

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DJANGO_SECURE_HSTS_SECONDS", None)
            self.assertEqual(_env_int("DJANGO_SECURE_HSTS_SECONDS", default=0), 0)

        with patch.dict(os.environ, {"DJANGO_SECURE_HSTS_SECONDS": "31536000"}):
            self.assertEqual(_env_int("DJANGO_SECURE_HSTS_SECONDS", default=0), 31536000)

        rf = RequestFactory()
        req = rf.get("/health/", secure=True)

        with override_settings(SECURE_HSTS_SECONDS=0):
            mw_off = SecurityMiddleware(lambda r: HttpResponse("ok"))
            res_off = mw_off(req)
            self.assertNotIn("Strict-Transport-Security", res_off.headers)

        with override_settings(SECURE_HSTS_SECONDS=3600):
            mw_on = SecurityMiddleware(lambda r: HttpResponse("ok"))
            res_on = mw_on(req)
            self.assertEqual(
                res_on.headers.get("Strict-Transport-Security"),
                "max-age=3600",
            )
