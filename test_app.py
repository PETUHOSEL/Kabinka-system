"""Проверки API на временной базе. Запускать через python -m unittest -v."""
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from app import create_app
from storage import JsonStorage, StorageError


class BookingTests(unittest.TestCase):
    def setUp(self):
        # Собственная база и часы для каждого теста. Настоящие брони не изменяются.
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "db.json"
        fixture = {
            "users": [{"id": "u1", "name": "Аня", "card_hex": "01 02 03 04"},
                      {"id": "u2", "name": "Илья", "card_hex": "00 0A B3 FF"}],
            "cabins": [{"id": "A1", "name": "Кабинка 1"}],
            "bookings": []
        }
        self.path.write_text(json.dumps(fixture), encoding="utf-8")
        self.storage = JsonStorage(self.path)
        self.clock = lambda: datetime(2027, 1, 15, 11, 45)
        self.app = create_app(self.path, self.clock)
        self.app.testing = True
        self.addCleanup(setattr, self.app.logger, "disabled", self.app.logger.disabled)
        self.app.logger.disabled = True
        self.a = self.login("u1")
        self.b = self.login("u2")
        self.slot = {"cabin_id": "A1", "date": "2027-01-15", "break_no": 2}

    def login(self, uid):
        client = self.app.test_client()
        self.assertEqual(client.post("/api/demo/session", json={"user_id": uid}).status_code, 204)
        return client

    def test_persistence_and_cancellation(self):
        result = self.a.post("/api/bookings", json={**self.slot, "user_id": "u2"})
        self.assertEqual(result.status_code, 201)
        item = result.json
        self.assertEqual(item["user_id"], "u1")
        self.assertEqual(item["end"], "2027-01-15T12:20:00")
        self.assertNotIn("card_hex", item)
        self.assertEqual(self.storage.read_db()["bookings"], [{**item, "card_hex": "01 02 03 04"}])
        # Новый экземпляр Flask читает уже записанное состояние с диска.
        self.app = create_app(self.path, self.clock)
        client = self.login("u1")
        self.assertEqual(client.get("/api/bookings/mine").json[0]["id"], item["id"])
        url = "/api/bookings/" + item["id"]
        self.assertEqual(self.b.delete(url).status_code, 403)
        self.assertEqual(client.delete(url).status_code, 204)
        self.assertEqual(self.storage.read_db()["bookings"], [])
        self.assertEqual(self.b.post("/api/bookings", json=self.slot).status_code, 201)

    def test_concurrent_requests(self):
        # Два независимых клиента стартуют одновременно в разных потоках.
        barrier = Barrier(2)

        def post(client):
            barrier.wait(timeout=3)
            return client.post("/api/bookings", json=self.slot).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(post, [self.a, self.b])), [201, 409])
        self.assertEqual(len(self.storage.read_db()["bookings"]), 1)

    def test_bad_requests_leave_file_unchanged(self):
        before = self.path.read_bytes()
        for change in [{"cabin_id": "unknown"}, {"date": None}, {"date": "bad"},
                       {"break_no": 1}, {"break_no": 0}, {"break_no": 4},
                       {"break_no": "2"}, {"break_no": True}]:
            result = self.a.post("/api/bookings", json={**self.slot, **change})
            self.assertEqual(result.status_code, 400)
        self.assertEqual(self.path.read_bytes(), before)

    def test_public_fields_and_statuses(self):
        self.assertEqual(self.app.test_client().get("/api/bookings/mine").status_code, 401)
        self.assertEqual(self.a.get("/data/db.json").status_code, 404)
        self.a.post("/api/bookings", json=self.slot)
        for client, expected in [(self.a, "mine"), (self.b, "busy")]:
            data = client.get("/api/schedule?date=2027-01-15").json
            slots = {s["start"][11:16]: s["status"] for s in data["cabins"][0]["slots"]}
            self.assertEqual(slots["10:00"], "past")
            self.assertEqual(slots["11:50"], expected)
            self.assertEqual(slots["13:50"], "free")
            for response in [data, client.get("/api/demo/users").json,
                             client.get("/api/bookings/mine").json]:
                self.assertNotIn("card_hex", json.dumps(response))
        self.assertEqual(self.b.get("/api/bookings/mine").json, [])

    def test_breaks(self):
        for number, (start, end) in enumerate([("10:00", "10:20"), ("11:50", "12:20"),
                                                ("13:50", "14:10")], 1):
            item = self.a.post("/api/bookings", json={**self.slot, "date": "2027-01-16",
                                                      "break_no": number}).json
            self.assertEqual(item["break_no"], number)
            self.assertEqual(item["start"], "2027-01-16T" + start + ":00")
            self.assertEqual(item["end"], "2027-01-16T" + end + ":00")

    def test_day_booking(self):
        slot = {**self.slot, "break_no": -1}
        item = self.a.post("/api/bookings", json=slot).json
        self.assertEqual(item["start"], "2027-01-15T00:00:00")
        self.assertEqual(item["end"], "2027-01-15T23:00:00")
        self.assertEqual(self.b.post("/api/bookings", json=self.slot).status_code, 409)
        self.a.delete("/api/bookings/" + item["id"])
        self.assertEqual(self.b.post("/api/bookings", json=self.slot).status_code, 201)
        self.assertEqual(self.a.post("/api/bookings", json=slot).status_code, 409)
        self.assertEqual(self.a.post("/api/bookings", json={**slot, "date": "2027-01-14"}).status_code, 400)

    def test_hex_format(self):
        before = self.path.read_bytes()
        for invalid in ("0102", "1 2 3 4", "01 02 03", "00 0A B3 FF"):
            with self.assertRaises(StorageError):
                self.storage.update_db(lambda db: db["users"][0].update(card_hex=invalid))
        self.assertEqual(before, self.path.read_bytes())
        self.a.post("/api/bookings", json=self.slot)
        cards = [u["card_hex"] for u in self.storage.read_db()["users"]]
        self.assertEqual(cards, ["01 02 03 04", "00 0A B3 FF"])

    def test_failed_replace_and_corrupt_file(self):
        before = self.path.read_bytes()
        with patch("storage.os.replace", side_effect=PermissionError):
            self.assertEqual(self.a.post("/api/bookings", json=self.slot).status_code, 503)
        self.assertEqual(before, self.path.read_bytes())
        self.path.write_bytes(b"{")
        self.assertEqual(self.a.post("/api/bookings", json=self.slot).status_code, 503)
        self.assertEqual(self.path.read_bytes(), b"{")
