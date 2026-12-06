"""Проверки сценария игрока и сохранности данных: python -m unittest discover -s tests -v."""

import json
import tempfile
import unittest
from pathlib import Path

from app import create_app


class GameTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = {"TESTING": True, "SECRET_KEY": "test-key-only", "DATABASE": str(Path(self.temp.name) / "test.sqlite3")}
        self.app = create_app(self.config)
        self.client = self.app.test_client()
        self.client.get("/")

    def tearDown(self):
        self.temp.cleanup()

    def post(self, path, data=None, client=None):
        client = client or self.client
        with client.session_transaction() as state:
            token = state["csrf"]
        return client.post(path, data={"csrf": token, **(data or {})}, follow_redirects=True)

    def test_pages_and_unknown_documents(self):
        paths = ["/", "/suspects", "/suspects/alex", "/suspects/daniel", "/evidence", "/evidence/audit", "/notebook", "/theory"]
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get("/evidence/secret").status_code, 404)
        self.assertEqual(self.client.get("/suspects/unknown").status_code, 404)
        self.assertEqual(self.client.get("/instance/secret.key").status_code, 404)

    def test_cyrillic_search_and_empty_search(self):
        response = self.client.get("/evidence", query_string={"q": "ПОВЫШЕНИИ"})
        text = response.get_data(as_text=True)
        self.assertIn("Разговор о повышении", text)
        self.assertNotIn('href="/evidence/audit"', text)
        self.assertIn("Материалы не найдены", self.client.get("/evidence?q=notfound123").get_data(as_text=True))

    def test_notebook_persists_across_app_restart(self):
        self.post("/notebook", {"name": "Следопыты", "notes": "Проверить PC-04"})
        cookie = self.client.get_cookie("session")
        restarted = create_app(self.config).test_client()
        restarted.set_cookie("session", cookie.value)
        text = restarted.get("/notebook").get_data(as_text=True)
        self.assertIn("Следопыты", text)
        self.assertIn("Проверить PC-04", text)

    def test_separate_teams_and_bookmark_toggle(self):
        self.post("/notebook", {"name": "Первая команда", "notes": "Чужой секрет"})
        self.post("/evidence/audit/bookmark")
        self.assertIn('href="/evidence/audit"', self.client.get("/evidence?saved=1").get_data(as_text=True))
        other = self.app.test_client()
        self.assertNotIn("Чужой секрет", other.get("/notebook").get_data(as_text=True))
        self.assertNotIn('href="/evidence/audit"', other.get("/evidence?saved=1").get_data(as_text=True))
        self.post("/evidence/audit/bookmark")
        self.assertNotIn('href="/evidence/audit"', self.client.get("/evidence?saved=1").get_data(as_text=True))

    def test_report_contains_saved_theory(self):
        self.post("/theory", {"suspect": "alex", "motive": "Проверить конфликт", "method": "Не установлен", "proof": "E-001"})
        response = self.client.get("/report")
        data = json.loads(response.data)
        self.assertEqual(data["Подозреваемый"], "Алекс Морган")
        self.assertEqual(data["Доказательства"], "E-001")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertNotIn("id", data)

    def test_csrf_and_validation_preserve_previous_notes(self):
        self.assertEqual(self.client.post("/notebook", data={"name": "BAD"}).status_code, 400)
        self.assertEqual(self.client.post("/notebook", data={"csrf": "неверный"}).status_code, 400)
        self.post("/notebook", {"name": "Команда", "notes": "Сохранено"})
        self.assertEqual(self.post("/notebook", {"name": " ", "notes": "Потерять"}).status_code, 400)
        self.assertIn("Сохранено", self.client.get("/notebook").get_data(as_text=True))
        self.assertEqual(self.post("/theory", {"suspect": "unknown"}).status_code, 400)
        self.assertEqual(self.post("/evidence/secret/bookmark").status_code, 404)

    def test_user_content_is_escaped(self):
        self.post("/notebook", {"name": "<script>alert(1)</script>", "notes": "</textarea><script>alert(2)</script>"})
        text = self.client.get("/notebook").get_data(as_text=True)
        self.assertNotIn("<script>", text)
        self.assertIn("&lt;script&gt;", text)


if __name__ == "__main__":
    unittest.main()
