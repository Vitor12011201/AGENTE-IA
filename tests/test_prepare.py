import unittest
from pathlib import Path
from unittest.mock import patch

from personal_ai.config import ROOT
from personal_ai.config import Settings
from personal_ai.models import LocalModel
from personal_ai.prepare import prepare


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.root = ROOT / "data" / "test-fixtures" / self._testMethodName
        self.settings = Settings("http://127.0.0.1:1234/v1", "gemma-4-e2b", "", 65536,
                                 "http://127.0.0.1:8765/v1", "personal-ai", 8765)

    def test_idempotent_and_isolated(self):
        catalog = type("Catalog", (), {"select": lambda *a: LocalModel("google/gemma-4-e2b", 65536)})()
        with patch("personal_ai.config.ROOT", self.root), patch("personal_ai.prepare.shutil.which", return_value="hermes"):
            home, _ = prepare(self.settings, catalog)
            key_before = (home / ".env").read_text()
            soul_before = (home / "SOUL.md").read_text()
            prepare(self.settings, catalog)
            self.assertEqual((home / ".env").read_text(), key_before)
            self.assertEqual((home / "SOUL.md").read_text(), soul_before)
            self.assertIn("api_server: []", (home / "config.yaml").read_text())

    def test_refuses_insufficient_context(self):
        catalog = type("Catalog", (), {"select": lambda *a: LocalModel("google/gemma-4-e2b", 4096)})()
        with patch("personal_ai.config.ROOT", self.root), patch("personal_ai.prepare.shutil.which", return_value="hermes"):
            with self.assertRaisesRegex(RuntimeError, "Contexto ativo"):
                prepare(self.settings, catalog)
            self.assertFalse(self.settings.profile_home.exists())
