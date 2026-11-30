import unittest
from unittest.mock import patch

from personal_ai.models import LMStudioCatalog


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.catalog = LMStudioCatalog("http://127.0.0.1:1234/v1")

    def test_selects_existing_gemma_with_active_context(self):
        with patch("personal_ai.models.json_request", return_value={"data": [{"id": "google/gemma-4-e2b"}]}), \
             patch.object(self.catalog, "loaded_contexts", return_value={"google/gemma-4-e2b": 65536}):
            model = self.catalog.select("gemma-4-e2b")
        self.assertEqual(model.identifier, "google/gemma-4-e2b")
        self.assertEqual(model.context_length, 65536)

    def test_rejects_ambiguous_preference(self):
        with patch("personal_ai.models.json_request", return_value={"data": [{"id": "gemma-a"}, {"id": "gemma-b"}]}):
            with self.assertRaisesRegex(ValueError, "ambigua"):
                self.catalog.select("gemma")

    def test_parses_loaded_context(self):
        output = "IDENTIFIER MODEL STATUS SIZE CONTEXT PARALLEL DEVICE TTL\ngoogle/gemma-4-e2b google/gemma-4-e2b IDLE 4.41 GB 65536 4 Local\n"
        result = type("Result", (), {"returncode": 0, "stdout": output})()
        with patch("personal_ai.models.shutil.which", return_value="lms"), \
             patch("personal_ai.models.subprocess.run", return_value=result):
            self.assertEqual(self.catalog.loaded_contexts(), {"google/gemma-4-e2b": 65536})
