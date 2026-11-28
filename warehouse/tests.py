from datetime import datetime, timedelta
from unittest import mock

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from warehouse.models import Operation, Pallet, Shuttle
from warehouse.services import StockConflict, daily_occupancy, load_pallet

PW = "a-long-test-password"


def client_for(role):
    user = User.objects.create_user(username=f"t_{role}", password=PW, role=role)
    client = APIClient()
    client.force_authenticate(user)
    return client, user


def load_body(**overrides):
    body = {"pallet_number": "P-100", "barcode": "BC-1000", "product_name": "Rice", "quantity": 5, "location": "B2"}
    return {**body, **overrides}


class AccessTests(TestCase):
    def test_health_is_public(self):
        self.assertEqual(APIClient().get("/health/").status_code, 200)

    def test_map_requires_login(self):
        self.assertEqual(APIClient().get("/api/warehouse/").status_code, 401)

    def test_every_role_can_view_map_and_shuttle(self):
        Shuttle.objects.create(identifier="SH-01", battery_percent=50)
        for role in ["admin", "auditor", "technician"]:
            client, _ = client_for(role)
            self.assertEqual(client.get("/api/warehouse/").status_code, 200)
            self.assertEqual(client.get("/api/shuttle/").json()["identifier"], "SH-01")

    def test_auditor_cannot_load_or_unload(self):
        client, _ = client_for("auditor")
        self.assertEqual(client.post("/api/pallets/load/", load_body()).status_code, 403)
        self.assertEqual(client.post("/api/locations/B2/unload/").status_code, 403)
        self.assertFalse(Pallet.objects.exists())

    def test_dashboard_is_auditor_and_admin_only(self):
        self.assertEqual(client_for("technician")[0].get("/api/dashboard/").status_code, 403)
        self.assertEqual(client_for("auditor")[0].get("/api/dashboard/").status_code, 200)
        self.assertEqual(client_for("admin")[0].get("/api/dashboard/").status_code, 200)


class LoadTests(TestCase):
    def setUp(self):
        self.client, self.user = client_for("technician")

    def test_load_stores_pallet_and_logs_operation(self):
        res = self.client.post("/api/pallets/load/", load_body(pallet_number="p-100", location="b2"))
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["pallet_number"], "P-100")  # normalised
        cell = next(l for l in self.client.get("/api/warehouse/").json()["locations"] if l["code"] == "B2")
        self.assertEqual(cell["pallet"]["product_name"], "Rice")
        self.assertEqual(Operation.objects.get().kind, "load")

    def test_rejects_invalid_input(self):
        cases = {
            "location": load_body(location="A1"),
            "location ": load_body(location="F9"),
            "quantity": load_body(quantity=0),
            "product_name": load_body(product_name="   "),
            "barcode": load_body(barcode="bad code!"),
            "pallet_number": load_body(pallet_number="ß" * 40),  # upper-cases to 80 chars, past the column
        }
        for field, body in cases.items():
            res = self.client.post("/api/pallets/load/", body)
            self.assertEqual(res.status_code, 400, field)
            self.assertIn(field.strip(), res.json())
        self.assertFalse(Pallet.objects.exists())

    def test_rejects_occupied_location_and_duplicate_codes(self):
        self.client.post("/api/pallets/load/", load_body())
        self.assertIn("location", self.client.post("/api/pallets/load/", load_body(pallet_number="P-2", barcode="BC-2")).json())
        dup = self.client.post("/api/pallets/load/", load_body(location="C3")).json()
        self.assertIn("pallet_number", dup)
        self.assertIn("barcode", dup)
        self.assertEqual(Pallet.objects.count(), 1)

    def test_database_constraint_catches_race(self):
        """If two sessions pass validation at once, the second insert becomes a 409, not a double booking."""
        data = load_body()
        load_pallet(self.user, data)
        with self.assertRaises(StockConflict):
            load_pallet(self.user, {**data, "pallet_number": "P-2", "barcode": "BC-2"})
        self.assertEqual(Pallet.objects.filter(location="B2").count(), 1)

    def test_pallet_number_reusable_after_unload(self):
        self.client.post("/api/pallets/load/", load_body())
        self.client.post("/api/locations/B2/unload/")
        self.assertEqual(self.client.post("/api/pallets/load/", load_body()).status_code, 201)


class UnloadTests(TestCase):
    def setUp(self):
        self.client, _ = client_for("technician")
        self.client.post("/api/pallets/load/", load_body())

    def test_unload_removes_from_stock_and_keeps_record(self):
        res = self.client.post("/api/locations/b2/unload/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "unloaded")
        warehouse = self.client.get("/api/warehouse/").json()
        self.assertEqual(warehouse["counts"]["occupied"], 0)
        self.assertEqual(Operation.objects.filter(kind="unload").count(), 1)

    def test_unload_empty_location_is_conflict(self):
        self.client.post("/api/locations/B2/unload/")
        self.assertEqual(self.client.post("/api/locations/B2/unload/").status_code, 409)
        self.assertEqual(Operation.objects.filter(kind="unload").count(), 1)

    def test_transfer_point_cannot_be_unloaded(self):
        self.assertEqual(self.client.post("/api/locations/A1/unload/").status_code, 400)


class HistoryTests(TestCase):
    def test_end_of_day_counts_and_today_matches_live(self):
        tz = timezone.get_current_timezone()
        now = timezone.make_aware(datetime(2026, 11, 28, 15, 0), tz)

        def at(day, hour):
            return timezone.make_aware(datetime(2026, 11, day, hour, 0), tz)

        def pallet(n, loc, loaded, unloaded=None):
            Pallet.objects.create(
                pallet_number=f"P{n}", barcode=f"B{n}00", product_name="x", quantity=1, location=loc,
                loaded_at=loaded, unloaded_at=unloaded, status="unloaded" if unloaded else "stored",
            )

        pallet(1, "B1", at(20, 9))              # before window, still stored
        pallet(2, "C1", at(23, 9), at(25, 10))  # stored 23rd and 24th only
        pallet(3, "D1", at(27, 9), at(27, 18))  # in and out same day: not counted
        pallet(4, "E1", at(28, 14))             # today, before now
        pallet(5, "B2", at(28, 16))             # after now: not yet counted
        points = daily_occupancy(now=now)
        self.assertEqual([p["date"] for p in points][0], "2026-11-22")
        self.assertEqual([p["occupied"] for p in points], [1, 2, 2, 1, 1, 1, 2])
        self.assertTrue(all(p["occupied"] + p["free"] == 24 for p in points))


class SeedTests(TestCase):
    env = {
        "EVAL_ADMIN_USERNAME": "eval_admin", "EVAL_ADMIN_PASSWORD": "admin-pass-1234",
        "EVAL_AUDITOR_PASSWORD": "auditor-pass-1234", "EVAL_TECHNICIAN_PASSWORD": "tech-pass-12345",
    }

    def test_seed_is_idempotent_and_reads_env(self):
        with mock.patch.dict("os.environ", self.env):
            call_command("seed_demo", stdout=mock.MagicMock(), stderr=mock.MagicMock())
            counts = (User.objects.count(), Pallet.objects.count(), Shuttle.objects.count())
            call_command("seed_demo", stdout=mock.MagicMock(), stderr=mock.MagicMock())
        self.assertEqual(counts, (User.objects.count(), Pallet.objects.count(), Shuttle.objects.count()))
        self.assertEqual(User.objects.get(username="eval_admin").role, "admin")
        self.assertTrue(User.objects.get(username="demo_technician").check_password("tech-pass-12345"))
        self.assertGreater(Pallet.objects.filter(status="stored").count(), 0)
        points = daily_occupancy()
        live = Pallet.objects.filter(status="stored").count()
        self.assertEqual(points[-1]["occupied"], live)  # today's point is the live map
        self.assertGreater(len({p["occupied"] for p in points}), 1)  # history actually varies

    def test_reseed_with_new_password_ends_old_sessions(self):
        from rest_framework.authtoken.models import Token
        with mock.patch.dict("os.environ", self.env):
            call_command("seed_demo", stdout=mock.MagicMock(), stderr=mock.MagicMock())
        user = User.objects.get(username="demo_technician")
        Token.objects.create(user=user)
        with mock.patch.dict("os.environ", self.env):  # same password: sessions survive a repeat setup
            call_command("seed_demo", stdout=mock.MagicMock(), stderr=mock.MagicMock())
        self.assertTrue(Token.objects.filter(user=user).exists())
        with mock.patch.dict("os.environ", {**self.env, "EVAL_TECHNICIAN_PASSWORD": "new-tech-pass-123"}):
            call_command("seed_demo", stdout=mock.MagicMock(), stderr=mock.MagicMock())
        self.assertFalse(Token.objects.filter(user=user).exists())

    def test_seed_without_passwords_creates_no_accounts(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            call_command("seed_demo", stdout=mock.MagicMock(), stderr=mock.MagicMock())
        self.assertFalse(User.objects.exists())
