"""Lightweight HTTP smoke tests (no pytest required: python -m unittest)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path


class OpenPrepSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        import app as app_module

        self.app_module = app_module
        self._tmp = tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".json", encoding="utf-8")
        self._tmp.write("[]")
        self._tmp.close()
        self._tmp_path = Path(self._tmp.name)
        app_module.DATA_FILE = self._tmp_path
        app_module._RESOURCE_CATALOG = None
        app_module._RESOURCE_CATALOG_MTIME = None
        app_module.app.config["TESTING"] = True
        app_module.app.config["WTF_CSRF_ENABLED"] = False
        self.client = app_module.app.test_client()

    def tearDown(self) -> None:
        self._tmp_path.unlink(missing_ok=True)

    def test_health_json(self) -> None:
        rv = self.client.get("/health")
        self.assertEqual(rv.status_code, 200)
        data = json.loads(rv.get_data(as_text=True))
        self.assertEqual(data.get("status"), "ok")

    def test_learn_index_ok(self) -> None:
        rv = self.client.get("/learn")
        self.assertEqual(rv.status_code, 200)

    def test_learning_hub_ok(self) -> None:
        rv = self.client.get("/learning")
        self.assertEqual(rv.status_code, 200)

    def test_toggle_unknown_slug_redirects(self) -> None:
        rv = self.client.post(
            "/resources/checklist/not-a-real-slug-xyz/toggle",
            data={"student_id": "OP000001", "next": "/learn"},
            follow_redirects=False,
        )
        self.assertIn(rv.status_code, (302, 303))

    def test_toggle_saves_completion(self) -> None:
        m = self.app_module
        slug = next((r["slug"] for r in m.get_resource_catalog() if r["kind"] == "task"), None)
        self.assertIsNotNone(slug, "curriculum should define at least one task slug")

        student = {
            "id": "OP999991",
            "roll_no": "",
            "name": "Unit Test User",
            "email": "",
            "phone": "",
            "course": "",
            "year": "1st Year",
            "company_track": "Product-Based",
            "target_role": "",
            "interests": "",
            "problems_solved": 0,
            "mock_interviews": 0,
            "gender": "",
            "dob": "",
            "guardian": "",
            "address": "",
            "status": "Active",
            "attendance": 70,
            "notes": "",
            "marks": {s: 50.0 for s in m.SUBJECTS},
            "completed_resources": [],
        }
        self._tmp_path.write_text(json.dumps([student]), encoding="utf-8")

        rv = self.client.post(
            f"/resources/checklist/{slug}/toggle",
            data={"student_id": "OP999991", "next": "/learn"},
            follow_redirects=False,
        )
        self.assertEqual(rv.status_code, 302)
        self.assertTrue(rv.headers.get("Location", "").endswith("/learn"))

        data = json.loads(self._tmp_path.read_text(encoding="utf-8"))
        self.assertEqual(len(data), 1)
        done = data[0].get("completed_resources") or []
        self.assertIn(slug, done)

        rv2 = self.client.post(
            f"/resources/checklist/{slug}/toggle",
            data={"student_id": "OP999991", "next": "/learn"},
            follow_redirects=False,
        )
        self.assertEqual(rv2.status_code, 302)
        data2 = json.loads(self._tmp_path.read_text(encoding="utf-8"))
        done2 = data2[0].get("completed_resources") or []
        self.assertNotIn(slug, done2)

    def test_attachment_path_traversal_returns_404(self) -> None:
        rv = self.client.get("/files/foo%2f..%2fbar")
        self.assertEqual(rv.status_code, 404)

    def test_safe_redirect_rejects_protocol_relative_next(self) -> None:
        m = self.app_module
        slug = next((r["slug"] for r in m.get_resource_catalog() if r["kind"] == "task"), None)
        self.assertIsNotNone(slug)
        student = {
            "id": "OP999992",
            "roll_no": "",
            "name": "Redirect Test",
            "email": "",
            "phone": "",
            "course": "",
            "year": "1st Year",
            "company_track": "Product-Based",
            "target_role": "",
            "interests": "",
            "problems_solved": 0,
            "mock_interviews": 0,
            "gender": "",
            "dob": "",
            "guardian": "",
            "address": "",
            "status": "Active",
            "attendance": 70,
            "notes": "",
            "marks": {s: 50.0 for s in m.SUBJECTS},
            "completed_resources": [],
        }
        self._tmp_path.write_text(json.dumps([student]), encoding="utf-8")
        rv = self.client.post(
            f"/resources/checklist/{slug}/toggle",
            data={"student_id": "OP999992", "next": "//evil.example/path"},
            follow_redirects=False,
        )
        self.assertEqual(rv.status_code, 302)
        loc = rv.headers.get("Location", "")
        self.assertNotIn("evil", loc)
        self.assertTrue(loc.startswith("/"))


if __name__ == "__main__":
    unittest.main()
