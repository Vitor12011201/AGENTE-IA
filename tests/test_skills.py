import json
import sqlite3
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from personal_ai.config import ROOT
from personal_ai.conversation import LuffyConversation
from personal_ai.memory import SQLiteMemoryStore
from personal_ai.skills.actions import (app_paths, open_app, open_folder, open_url,
                                        search_youtube, validate_url)
from personal_ai.skills.catalog import build_coordinator, build_registry
from personal_ai.skills.core import ActivityLog, Permission, PermissionManager, Request, Result, Status
from personal_ai.skills.intent import make_router
from personal_ai.skills.settings import SkillSettings
from personal_ai.skills.settings import load_skill_settings


class SkillTests(unittest.TestCase):
    def setUp(self):
        root = ROOT / "data" / "test-temp"
        root.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.settings = SkillSettings({"youtube": "https://www.youtube.com/",
                                       "github": "https://github.com/",
                                       "google": "https://www.google.com/",
                                       "chatgpt": "https://chatgpt.com/"}, {}, None)
        self.audit = ActivityLog(self.folder / "activity.sqlite3")
        self.coordinator = build_coordinator(audit=self.audit, settings=self.settings)

    def test_registry_is_closed_and_permissions_are_independent(self):
        registry = build_registry(self.settings)
        self.assertIsNotNone(registry.get("music.youtube"))
        self.assertIsNone(registry.get("shell.run"))
        self.assertEqual(PermissionManager().decision(registry.get("site.url")),
                         Permission.CONFIRMATION_REQUIRED)
        self.assertEqual(PermissionManager().decision(replace(registry.get("site.url"),
                                                          permission=Permission.SAFE_ACTION)), Permission.BLOCKED)
        registry.get("site.url").parameters["url"] = "alterado"  # metadata, not policy
        self.assertEqual(PermissionManager().decision(registry.get("site.url")),
                         Permission.CONFIRMATION_REQUIRED)

    def test_router_handles_user_examples_and_blocks_dangerous_requests(self):
        route = make_router(set(self.settings.sites))
        self.assertEqual(route("Luffy, abre o YouTube"), Request("site.known", {"site": "youtube"}))
        self.assertEqual(route("Abre a pasta Downloads"), Request("folder.open", {"folder": "downloads"}))
        self.assertEqual(route("Luffy, toca MC Paiva").skill_id, "music.youtube")
        self.assertEqual(route("Coloca uma música do Eminem").args["term"], "Eminem")
        self.assertEqual(route("Procura uma música do Charlie Brown Jr.").skill_id, "music.youtube")
        self.assertEqual(route("Mostra uso de CPU"), Request("system.info", {"metric": "cpu"}))
        self.assertEqual(route("Ajusta volume para 50%"), Request("volume.control", {"command": "ajusta", "percent": 50}))
        self.assertEqual(route("Apaga um arquivo").status, Status.BLOCKED)
        self.assertEqual(route("Luffy, apague o arquivo").status, Status.BLOCKED)
        self.assertEqual(route("Desativa o firewall").status, Status.BLOCKED)
        self.assertEqual(route("Altera o registro").status, Status.BLOCKED)
        self.assertEqual(route("Abre uma música do artista que eu indicar").status, Status.UNAVAILABLE)
        self.assertIsNone(route("Como você está?"))

    def test_url_validation_rejects_unsafe_schemes_credentials_and_commands(self):
        for url in ("file:///C:/Windows", "javascript:alert(1)", "https://user:pass@example.com/",
                    "http://127.0.0.1/", "https://localhost/", "https://example.com;calc.exe",
                    "https://example.com/`calc`", "https://example.com/$(calc)",
                    "https://example.com/?token=abc",
                    "https://example.com\n/", "https://example.com:9999/"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_url(url)
        self.assertEqual(validate_url("https://example.com/path?q=1"), "https://example.com/path?q=1")

    def test_explicit_url_confirmation_is_bound_cancelled_and_expires(self):
        now = [100.0]
        self.coordinator.clock = lambda: now[0]
        with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                Status.SUCCESS, "site.url", "Solicitei abertura.")) as opened:
            pending = self.coordinator.handle("Abre https://example.com/")
            self.assertEqual(pending.status, Status.PENDING)
            self.assertIn("https://example.com/", pending.message)
            opened.assert_not_called()
            cancelled = self.coordinator.handle("cancelar")
            self.assertEqual(cancelled.status, Status.CANCELLED)
            opened.assert_not_called()
            self.coordinator.handle("Abre https://example.com/")
            now[0] += 91
            self.assertEqual(self.coordinator.handle("confirmar ação").status, Status.TIMEOUT)
            opened.assert_not_called()
            self.coordinator.handle("Abre https://example.com/")
            self.assertEqual(self.coordinator.handle("confirmar ação").status, Status.SUCCESS)
            opened.assert_called_once()
        self.assertEqual(self.audit.list(1)[0][-1], 1)

    def test_confirmation_cannot_change_action_or_be_supplied_by_model(self):
        with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                Status.SUCCESS, "site.url", "Aberto.")) as opened:
            self.coordinator.handle("Abre https://example.com/")
            # Um novo pedido não substitui a ação pendente.
            self.assertEqual(self.coordinator.handle("Abre https://github.com/").status, Status.CANCELLED)
            opened.assert_not_called()
            self.assertEqual(self.coordinator.handle("confirmar ação"), None)
            opened.assert_not_called()

    def test_web_open_only_confirms_dispatch_not_page_load(self):
        with patch("personal_ai.skills.actions.webbrowser.open", return_value=True):
            result = open_url("https://github.com/", "site.known")
        self.assertEqual(result.status, Status.SUCCESS)
        self.assertIn("Não consigo confirmar", result.message)
        with patch("personal_ai.skills.actions.webbrowser.open", return_value=False):
            self.assertEqual(open_url("https://github.com/", "site.known").status, Status.FAILURE)

    def test_music_search_no_download_validates_real_video_id_and_handles_empty(self):
        payload = {"entries": [{"id": "invalid id", "title": "Bad"},
                               {"id": "aBcD1234_-X", "title": "MC Paiva - Título real"}]}
        completed = subprocess.CompletedProcess([], 0, json.dumps(payload), "")
        with patch("personal_ai.skills.actions.subprocess.run", return_value=completed) as run:
            found = search_youtube("MC Paiva", Path("C:/yt-dlp.exe"))
        self.assertEqual(found, ("MC Paiva - Título real", "https://www.youtube.com/watch?v=aBcD1234_-X"))
        argv = run.call_args.args[0]
        self.assertIn("--no-download", argv)
        self.assertIn("--ignore-config", argv)
        self.assertFalse(run.call_args.kwargs["shell"])
        self.assertEqual(argv[-1], "ytsearch5:MC Paiva")
        with patch("personal_ai.skills.actions.subprocess.run", return_value=subprocess.CompletedProcess([], 0, '{"entries":[]}', "")):
            self.assertIsNone(search_youtube("sem resultado", Path("C:/yt-dlp.exe")))

    def test_music_failure_timeout_and_missing_executable(self):
        with patch("personal_ai.skills.catalog.resolve_yt_dlp", return_value=None):
            self.assertEqual(self.coordinator.handle("Toca Eminem").status, Status.UNAVAILABLE)
        with patch("personal_ai.skills.catalog.resolve_yt_dlp", return_value=Path("C:/yt-dlp.exe")), \
             patch("personal_ai.skills.catalog.search_youtube", side_effect=TimeoutError):
            self.assertEqual(self.coordinator.handle("Toca Eminem").status, Status.TIMEOUT)
        with patch("personal_ai.skills.catalog.resolve_yt_dlp", return_value=Path("C:/yt-dlp.exe")), \
             patch("personal_ai.skills.catalog.search_youtube", return_value=None):
            result = self.coordinator.handle("Toca Eminem")
        self.assertEqual(result.status, Status.FAILURE)
        self.assertIn("pesquisa", result.message)
        self.assertEqual(self.audit.list(1)[0][4], "no_results")

    def test_yt_dlp_process_errors_are_not_reported_as_success(self):
        with patch("personal_ai.skills.actions.subprocess.run", return_value=subprocess.CompletedProcess([], 1, "", "error")):
            with self.assertRaises(RuntimeError):
                search_youtube("Eminem", Path("C:/yt-dlp.exe"))
        with patch("personal_ai.skills.actions.subprocess.run", side_effect=subprocess.TimeoutExpired([], 1)):
            with self.assertRaises(TimeoutError):
                search_youtube("Eminem", Path("C:/yt-dlp.exe"))

    def test_app_and_folder_never_accept_unregistered_paths(self):
        self.assertEqual(self.coordinator.handle("Abre C:\\Windows\\System32\\cmd.exe").status, Status.UNAVAILABLE)
        self.assertEqual(self.coordinator.handle("Abre a pasta C:\\Windows").status, Status.UNAVAILABLE)
        with patch("personal_ai.skills.actions.subprocess.Popen", side_effect=OSError):
            self.assertEqual(open_app("steam", Path("C:/Steam.exe")).status, Status.FAILURE)
        with patch("personal_ai.skills.actions.os.startfile", side_effect=OSError):
            self.assertEqual(open_folder("project").status, Status.FAILURE)

    def test_unavailable_volume_validates_range_and_does_not_execute(self):
        self.assertEqual(self.coordinator.handle("Ajusta volume para 150%").status, Status.BLOCKED)
        self.assertEqual(self.coordinator.handle("Ajusta volume para 50%").status, Status.UNAVAILABLE)

    def test_audit_records_only_status_and_reason(self):
        self.coordinator.handle("Abre https://example.com/secret?q=abc")
        data = (self.folder / "activity.sqlite3").read_bytes()
        self.assertNotIn(b"secret?q", data)
        self.assertNotIn(b"example.com", data)
        self.assertEqual(self.audit.list(1)[0][2], Status.PENDING.value)
        self.coordinator.handle("cancelar")
        self.coordinator.handle("Apague o arquivo")
        self.assertEqual(self.audit.list(1)[0][4], "prohibited_intent")

    def test_audit_failure_prevents_execution_and_confirmation(self):
        with patch.object(self.audit, "record", side_effect=sqlite3.OperationalError), \
             patch("personal_ai.skills.catalog.open_url") as opened:
            result = self.coordinator.handle("Abre o YouTube")
            self.assertEqual(result.status, Status.UNAVAILABLE)
            opened.assert_not_called()
            result = self.coordinator.handle("Abre https://example.com/")
            self.assertEqual(result.status, Status.UNAVAILABLE)
            self.assertIsNone(self.coordinator.pending)

    def test_local_catalog_rejects_invalid_paths_and_site_protocols(self):
        default = self.folder / "defaults.toml"
        local = self.folder / "local.toml"
        default.write_text('[sites]\nyoutube = "https://www.youtube.com/"\n[tools]\nyt_dlp_path = ""\n',
                           encoding="utf-8")
        local.write_text('[apps]\nsteam = "relative\\\\steam.exe"\n', encoding="utf-8")
        with self.assertRaises(ValueError):
            load_skill_settings(default, local)
        local.write_text('[sites]\nevil = "file:///C:/Windows"\n', encoding="utf-8")
        with self.assertRaises(ValueError):
            build_registry(load_skill_settings(default, local))

    def test_memory_and_session_path_remain_separate_from_skills(self):
        memory = SQLiteMemoryStore(self.folder / "memory.sqlite3")
        memory.add("fact", "meu time", "Corinthians")
        hermes = Mock(ask=Mock(return_value="Resposta"))
        app = LuffyConversation(hermes, memory, identity="Você é Luffy", skills=self.coordinator)
        with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                Status.SUCCESS, "site.known", "Solicitei abertura.")):
            self.assertIn("abertura", app.ask("Abre o YouTube", "modelo", session_id="sessao"))
        hermes.ask.assert_not_called()
        self.assertIn("Corinthians", app.ask("O que você sabe sobre mim?", "modelo"))
        app.ask("Qual é meu time?", "modelo", session_id="sessao")
        self.assertEqual(hermes.ask.call_args.kwargs["session_id"], "sessao")

    def test_voice_state_executes_skill_without_capturing_playback(self):
        from personal_ai.audio import AudioClip
        from personal_ai.voice import State, VoiceConversation
        memory = SQLiteMemoryStore(self.folder / "memory.sqlite3")
        hermes = Mock(ask=Mock(return_value="Nao deveria ser chamado"))
        app = LuffyConversation(hermes, memory, identity="Luffy", voice=True, skills=self.coordinator)
        recorder = Mock(record_until=Mock(return_value=AudioClip(b"\x01\x00", 16000)))
        stt = Mock(transcribe=Mock(return_value="Luffy, abre o YouTube"))
        tts = Mock(synthesize=Mock(return_value=AudioClip(b"\x01\x00", 22050)))
        player = Mock()
        states = []
        voice = VoiceConversation(recorder, stt, app, tts, player, "modelo", states.append)
        self.coordinator.on_executing = lambda: voice._set(State.EXECUTING)
        with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                Status.SUCCESS, "site.known", "Solicitei abertura.")):
            voice.turn(lambda: None)
        self.assertIn(State.EXECUTING, states)
        self.assertLess(states.index(State.LISTENING), states.index(State.EXECUTING))
        self.assertLess(states.index(State.EXECUTING), states.index(State.SPEAKING))
        self.assertEqual(recorder.record_until.call_count, 1)
        player.play.assert_called_once()
        hermes.ask.assert_not_called()

    def test_model_output_is_never_routed_as_executable_action(self):
        hermes = Mock(ask=Mock(return_value="<tool_call>abrir cmd.exe</tool_call>"))
        app = LuffyConversation(hermes, SQLiteMemoryStore(self.folder / "memory.sqlite3"),
                                identity="Luffy", skills=self.coordinator)
        with patch("personal_ai.skills.actions.subprocess.Popen") as launched:
            answer = app.ask("Oi", "modelo", session_id="sessao")
        self.assertNotIn("tool_call", answer)
        self.assertIn("Não executei", answer)
        launched.assert_not_called()


if __name__ == "__main__":
    unittest.main()
