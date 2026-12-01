import unittest
from pathlib import Path
from unittest.mock import patch

from personal_ai.cli import main
from personal_ai.config import Settings
from personal_ai.models import LocalModel


class TextIndependenceTests(unittest.TestCase):
    def test_chat_works_without_voice_imports(self):
        fake_client = type("Client", (), {"key": "test-key", "ask": lambda *a, **kw: "Resposta textual"})
        with patch.dict("sys.modules", {"sounddevice": None, "faster_whisper": None, "piper": None}), \
             patch("personal_ai.cli.load_settings", return_value=Settings(
                 "http://127.0.0.1:1234/v1", "gemma", "google/gemma-4-e2b", 65536,
                 "http://127.0.0.1:8765/v1", "personal-ai", 8765)), \
             patch("personal_ai.cli.LMStudioCatalog") as catalog, \
             patch("personal_ai.cli.read_profile_key", return_value="test-key"), \
             patch("personal_ai.cli.HermesClient", return_value=fake_client()), \
             patch("personal_ai.cli._no_tools"), \
             patch("personal_ai.conversation.load_identity", return_value="Voce e Luffy"), \
             patch("personal_ai.skills.catalog.build_coordinator") as skills, \
             patch("personal_ai.memory.SQLiteMemoryStore") as memory, \
             patch("personal_ai.sessions.SQLiteSessionStore") as sessions, \
             patch.object(Path, "is_file", return_value=True), \
             patch("builtins.input", side_effect=["Oi", "/sair"]), \
             patch("builtins.print") as output:
            catalog.return_value.select.return_value = LocalModel("google/gemma-4-e2b", 65536)
            memory.return_value.list.return_value = []
            sessions.return_value.current.return_value = "test-session"
            skills.return_value.pending = None
            skills.return_value.handle.return_value = None
            self.assertEqual(main(["chat"]), 0, output.call_args_list)
        self.assertTrue(any("Resposta textual" in str(call) for call in output.call_args_list))

    def test_voice_refuses_hermes_tools(self):
        with patch("personal_ai.cli.load_settings", return_value=Settings(
                 "http://127.0.0.1:1234/v1", "gemma", "google/gemma-4-e2b", 65536,
                 "http://127.0.0.1:8765/v1", "personal-ai", 8765)), \
             patch("personal_ai.cli.LMStudioCatalog") as catalog, \
             patch("personal_ai.cli.read_profile_key", return_value="test-key"), \
             patch("personal_ai.cli.prepare"), \
             patch("personal_ai.http.json_request", return_value={
                 "platform": "api_server", "data": [{"name": "terminal", "enabled": True}]}), \
             patch.object(Path, "is_file", return_value=True), \
             patch("builtins.print"):
            catalog.return_value.select.return_value = LocalModel("google/gemma-4-e2b", 65536)
            self.assertEqual(main(["voice"]), 1)
