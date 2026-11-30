"""Fluxo completo de conversa: somente efeitos externos são substituídos."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from personal_ai.audio import AudioClip
from personal_ai.config import ROOT
from personal_ai.conversation import LuffyConversation
from personal_ai.memory import SQLiteMemoryStore
from personal_ai.skills.catalog import build_coordinator
from personal_ai.skills.core import ActivityLog, Result, Status
from personal_ai.skills.settings import SkillSettings
from personal_ai.voice import VoiceConversation


class ConversationRoutingTests(unittest.TestCase):
    def setUp(self):
        base = ROOT / "data" / "test-temp"
        base.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        self.events = []
        self.hermes = Mock(ask=Mock(return_value="Resposta informativa."))
        settings = SkillSettings({"youtube": "https://www.youtube.com/"}, {}, None)
        self.coordinator = build_coordinator(audit=ActivityLog(folder / "activity.sqlite3"),
                                              settings=settings)
        self.app = LuffyConversation(self.hermes, SQLiteMemoryStore(folder / "memory.sqlite3"),
                                     identity="Luffy", skills=self.coordinator,
                                     trace=lambda event, details: self.events.append((event, details)))

    def test_exact_transcript_executes_site_and_never_calls_hermes(self):
        phrase = "Olá, Olá! E aí, agora você consegue abrir o YouTube para mim?"
        self.app.identity = "Texto sintético: o modelo não consegue abrir sites."
        with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                Status.SUCCESS, "site.known", "Abertura solicitada.")) as opened:
            answer = self.app.ask(phrase, "modelo", session_id="sessao-antiga")
        self.assertEqual(answer, "Abertura solicitada.")
        opened.assert_called_once_with("https://www.youtube.com/", "site.known")
        self.hermes.ask.assert_not_called()
        self.assertEqual(self.app.last_skill_result.skill_id, "site.known")
        self.assertIn("deterministic", [event for event, _ in self.events])
        self.assertIn("validation", [event for event, _ in self.events])
        self.assertIn("permission", [event for event, _ in self.events])
        self.assertIn("result", [event for event, _ in self.events])
        self.assertNotIn("semantic", [event for event, _ in self.events])
        self.assertNotIn("forward_to_chat", [event for event, _ in self.events])
        self.assertEqual(self.coordinator.audit.list(1)[0][2], Status.SUCCESS.value)

    def test_greeting_steam_and_calculator_use_same_executor(self):
        with patch("personal_ai.skills.catalog.open_app", return_value=Result(
                Status.SUCCESS, "app.open", "Inicialização solicitada.")) as opened:
            self.assertEqual(self.app.ask("Fala, mano, tudo bem? Abre a Steam pra mim.", "modelo"),
                             "Inicialização solicitada.")
            self.assertEqual(self.app.ask("Você pode abrir a calculadora?", "modelo"),
                             "Inicialização solicitada.")
        self.assertEqual([call.args[0] for call in opened.call_args_list], ["steam", "calculator"])
        self.hermes.ask.assert_not_called()

    def test_music_request_searches_then_reports_actual_result(self):
        with patch("personal_ai.skills.catalog.resolve_yt_dlp", return_value=Path("C:/yt-dlp.exe")), \
             patch("personal_ai.skills.catalog.search_youtube", return_value=(
                 "Título sintético de teste", "https://www.youtube.com/watch?v=aBcD1234_-X")) as search, \
             patch("personal_ai.skills.catalog.open_url", return_value=Result(
                 Status.SUCCESS, "music.youtube", "Abertura solicitada.")) as opened:
            answer = self.app.ask("Luffy, será que você consegue colocar uma música do MC Paiva?",
                                  "modelo")
        search.assert_called_once()
        self.assertEqual(search.call_args.args[0], "MC Paiva")
        opened.assert_called_once()
        self.assertIn("Título sintético de teste", answer)
        self.hermes.ask.assert_not_called()

    def test_informative_and_negative_inputs_do_not_execute(self):
        with patch("personal_ai.skills.catalog.open_url") as opened, \
             patch("personal_ai.skills.catalog.open_app") as apps:
            for phrase in ("O que é o YouTube?", "Não abra o YouTube.",
                           "Como faço para abrir o YouTube?"):
                with self.subTest(phrase=phrase):
                    self.assertEqual(self.app.ask(phrase, "modelo", session_id="sessao-antiga"),
                                     "Resposta informativa.")
        opened.assert_not_called()
        apps.assert_not_called()
        self.assertEqual(self.hermes.ask.call_count, 3)
        self.assertTrue(all(call.kwargs["session_id"] == "sessao-antiga"
                            for call in self.hermes.ask.call_args_list))

    def test_unresolved_action_does_not_fall_through_to_chat(self):
        with patch("personal_ai.skills.catalog.open_url") as opened:
            answer = self.app.ask("Abra o site desconhecido", "modelo")
        self.assertIn("reformular", answer)
        opened.assert_not_called()
        self.hermes.ask.assert_not_called()
        self.assertIn("semantic", [event for event, _ in self.events])
        self.assertNotIn("forward_to_chat", [event for event, _ in self.events])

    def test_multiple_action_clauses_require_clarification(self):
        with patch("personal_ai.skills.catalog.open_url") as opened:
            answer = self.app.ask("Olá! Abre o YouTube. Abre o GitHub.", "modelo")
            mixed = self.app.ask("O que é o YouTube? Abra o YouTube.", "modelo")
        self.assertIn("interpretação", answer)
        self.assertIn("interpretação", mixed)
        opened.assert_not_called()
        self.hermes.ask.assert_not_called()
        self.events.clear()
        answer = self.app.ask("Acho que abrir o YouTube seria bom", "modelo")
        self.assertIn("interpretação", answer)
        self.assertNotIn("forward_to_chat", [event for event, _ in self.events])

    def test_voice_uses_same_conversation_and_router(self):
        self.app.voice = True
        recorder = Mock(record_until=Mock(return_value=AudioClip(b"\x01\x00", 16000)))
        stt = Mock(transcribe=Mock(return_value=(
            "Olá, Olá! E aí, agora você consegue abrir o YouTube para mim?")))
        tts = Mock(synthesize=Mock(return_value=AudioClip(b"\x01\x00", 22050)))
        player = Mock()
        voice = VoiceConversation(recorder, stt, self.app, tts, player, "modelo")
        with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                Status.SUCCESS, "site.known", "Abertura solicitada.")) as opened:
            transcript, answer = voice.turn(lambda: None)
        self.assertTrue(transcript.startswith("Olá, Olá!"))
        self.assertEqual(answer, "Abertura solicitada.")
        opened.assert_called_once()
        player.play.assert_called_once()
        self.hermes.ask.assert_not_called()


if __name__ == "__main__":
    unittest.main()
