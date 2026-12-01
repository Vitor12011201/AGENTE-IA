"""Regressões de fala natural e classificação sem executar programas reais."""
import unittest
from unittest.mock import Mock, patch

from personal_ai.skills.catalog import build_registry
from personal_ai.skills.core import Request, Result, Status
from personal_ai.skills.intent import make_router
from personal_ai.skills.semantic import classify
from personal_ai.skills.settings import SkillSettings


class NaturalIntentTests(unittest.TestCase):
    def setUp(self):
        self.sites = {"youtube", "github", "google", "chatgpt"}
        self.route = make_router(self.sites)
        self.registry = build_registry(SkillSettings({name: "https://" + name + ".com/"
                                                     for name in self.sites}, {}, None))

    def test_real_transcripts_and_natural_youtube_requests(self):
        phrases = (
            "E é man, você já está preparado, já abri o YouTube pra mim?",
            "Abra o YouTube site, o YouTube para mim agora.",
            "Abra o YouTube.", "Luffy, abre o YouTube.",
            "Você consegue abrir o YouTube para mim?",
            "Abre o site do YouTube agora.", "Mano, entra no YouTube.",
            "Coloca o YouTube aí.", "Eu queria que você abrisse o YouTube.",
            "Você poderia abrir o YouTube pra mim?",
        )
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertEqual(self.route(phrase), Request("site.known", {"site": "youtube"}))

    def test_other_catalog_targets_and_metrics(self):
        cases = {
            "Por favor, abre a Steam pra mim": Request("app.open", {"app": "steam"}),
            "Luffy, você pode abrir o VS Code agora?": Request("app.open", {"app": "vscode"}),
            "Abra a Calculadora para mim": Request("app.open", {"app": "calculator"}),
            "Abre a pasta Downloads, por favor": Request("folder.open", {"folder": "downloads"}),
            "Você consegue abrir meus Documentos?": Request("folder.open", {"folder": "documents"}),
            "Mostra o uso de CPU": Request("system.info", {"metric": "cpu"}),
            "Qual o uso de RAM?": Request("system.info", {"metric": "ram"}),
            "Toca MC Paiva": Request("music.youtube", {"term": "MC Paiva"}),
        }
        for phrase, expected in cases.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(self.route(phrase), expected)

    def test_initials_inside_artist_name_are_not_sentence_boundaries(self):
        for phrase in ("Toca M.C. Paiva.", "Coloca uma música do M.C. Paiva.",
                       "Oi. Toca M.C. Paiva."):
            with self.subTest(phrase=phrase):
                self.assertEqual(self.route(phrase),
                                 Request("music.youtube", {"term": "M.C. Paiva"}))
        self.assertEqual(self.route("Oi. Abre o YouTube."),
                         Request("site.known", {"site": "youtube"}))

    def test_informative_negative_quoted_and_ambiguous_requests(self):
        for phrase in ("O que é o YouTube?", "Como funciona o YouTube?",
                       "Você abriu o YouTube anteriormente?", "Não abra o YouTube.",
                       "Como eu faço para abrir o YouTube?",
                       "Qual é a diferença entre YouTube e Twitch?",
                       'Ele disse "abra o YouTube".'):
            with self.subTest(phrase=phrase):
                self.assertIsNone(self.route(phrase))
        self.assertEqual(self.route("Abre YouTube ou GitHub").skill_id, "intent.ambiguous")
        self.assertEqual(self.route("Abra o YouTube e mostra CPU").skill_id, "intent.ambiguous")
        self.assertEqual(self.route("Abre o YouTube no computador"),
                         Request("site.known", {"site": "youtube"}))
        self.assertEqual(self.route("Apague um arquivo").status, Status.BLOCKED)
        self.assertEqual(self.route("Abre o YouTube e execute calc").status, Status.BLOCKED)
        self.assertIsNone(self.route("Ele disse abre o YouTube"))

    def test_semantic_validated_request_and_isolated_session(self):
        hermes = Mock(ask=Mock(return_value='{"intent":"site.known","arguments":{"site":"youtube"}}'))
        result = classify("Inicie o YouTube para mim", "modelo-atual", hermes, self.registry, self.sites)
        self.assertEqual(result, Request("site.known", {"site": "youtube"}))
        self.assertEqual(hermes.ask.call_args.args[1], "modelo-atual")
        self.assertTrue(hermes.ask.call_args.kwargs["session_id"].startswith("intent-"))

    def test_semantic_rejects_invalid_json_skill_arguments_and_hallucinated_target(self):
        responses = (
            "```json\n{}\n```", "{}", "[]",
            '{"intent":"shell.run","arguments":{"command":"calc.exe"}}',
            '{"intent":"site.known","arguments":{"site":"youtube","command":"calc"}}',
            '{"intent":"site.known","arguments":{"site":"github"}}',
            '{"intent":"site.url","arguments":{"url":"javascript:alert(1)"}}',
            '{"intent":"none","arguments":{}}',
        )
        for response in responses:
            with self.subTest(response=response):
                hermes = Mock(ask=Mock(return_value=response))
                result = classify("Inicie o YouTube para mim", "modelo", hermes,
                                  self.registry, self.sites)
                self.assertIsInstance(result, Result)
                self.assertEqual(result.skill_id, "intent.ambiguous")

    def test_text_uses_fast_route_without_model_classifier(self):
        import tempfile
        from pathlib import Path
        from personal_ai.conversation import LuffyConversation
        from personal_ai.memory import SQLiteMemoryStore
        from personal_ai.skills.catalog import build_coordinator
        from personal_ai.skills.core import ActivityLog
        from personal_ai.config import ROOT
        with tempfile.TemporaryDirectory(dir=ROOT / "data" / "test-temp") as folder:
            settings = SkillSettings({"youtube": "https://www.youtube.com/"}, {}, None)
            coordinator = build_coordinator(audit=ActivityLog(Path(folder) / "activity.sqlite3"),
                                            settings=settings)
            hermes = Mock(ask=Mock(return_value="Não deveria ser chamado"))
            app = LuffyConversation(hermes, SQLiteMemoryStore(Path(folder) / "memory.sqlite3"),
                                    identity="Luffy", skills=coordinator)
            with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                    Status.SUCCESS, "site.known", "Abertura solicitada.")) as opened:
                answer = app.ask("Abra o YouTube site, o YouTube para mim agora.", "modelo")
            self.assertEqual(answer, "Abertura solicitada.")
            opened.assert_called_once()
            hermes.ask.assert_not_called()

    def test_semantic_fallback_executes_only_validated_registry_request(self):
        import tempfile
        from pathlib import Path
        from personal_ai.conversation import LuffyConversation
        from personal_ai.memory import SQLiteMemoryStore
        from personal_ai.skills.catalog import build_coordinator
        from personal_ai.skills.core import ActivityLog
        from personal_ai.config import ROOT
        with tempfile.TemporaryDirectory(dir=ROOT / "data" / "test-temp") as folder:
            settings = SkillSettings({"youtube": "https://www.youtube.com/"}, {}, None)
            coordinator = build_coordinator(audit=ActivityLog(Path(folder) / "activity.sqlite3"),
                                            settings=settings)
            hermes = Mock(ask=Mock(return_value='{"intent":"site.known","arguments":{"site":"youtube"}}'))
            app = LuffyConversation(hermes, SQLiteMemoryStore(Path(folder) / "memory.sqlite3"),
                                    identity="Luffy", skills=coordinator)
            with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                    Status.SUCCESS, "site.known", "Abertura solicitada.")) as opened:
                self.assertEqual(app.ask("Você poderia me levar ao YouTube?", "modelo"),
                                 "Abertura solicitada.")
            opened.assert_called_once()
            self.assertEqual(hermes.ask.call_count, 1)
            self.assertEqual(coordinator.audit.list(1)[0][1:3], ("site.known", "SUCCESS"))
            hermes.ask.reset_mock(return_value=True)
            hermes.ask.return_value = '{"intent":"shell.run","arguments":{"command":"calc"}}'
            with patch("personal_ai.skills.catalog.open_url") as opened:
                self.assertIn("reformular", app.ask("Você poderia me levar ao YouTube?", "modelo"))
            opened.assert_not_called()

    def test_semantic_url_still_requires_separate_user_confirmation(self):
        import tempfile
        from pathlib import Path
        from personal_ai.skills.catalog import build_coordinator
        from personal_ai.skills.core import ActivityLog
        from personal_ai.config import ROOT
        with tempfile.TemporaryDirectory(dir=ROOT / "data" / "test-temp") as folder:
            settings = SkillSettings({"youtube": "https://www.youtube.com/"}, {}, None)
            coordinator = build_coordinator(audit=ActivityLog(Path(folder) / "activity.sqlite3"),
                                            settings=settings)
            suggestion = lambda text, registry: Request("site.url", {"url": "https://example.com/"})
            with patch("personal_ai.skills.catalog.open_url") as opened:
                result = coordinator.handle("Você poderia me levar a https://example.com/?",
                                            semantic=suggestion)
                self.assertEqual(result.status, Status.PENDING)
                opened.assert_not_called()
                self.assertEqual(coordinator.handle("cancelar").status, Status.CANCELLED)
                opened.assert_not_called()

    def test_real_voice_transcript_uses_same_fast_route(self):
        import tempfile
        from pathlib import Path
        from personal_ai.audio import AudioClip
        from personal_ai.config import ROOT
        from personal_ai.conversation import LuffyConversation
        from personal_ai.memory import SQLiteMemoryStore
        from personal_ai.skills.catalog import build_coordinator
        from personal_ai.skills.core import ActivityLog
        from personal_ai.voice import VoiceConversation
        with tempfile.TemporaryDirectory(dir=ROOT / "data" / "test-temp") as folder:
            settings = SkillSettings({"youtube": "https://www.youtube.com/"}, {}, None)
            coordinator = build_coordinator(audit=ActivityLog(Path(folder) / "activity.sqlite3"),
                                            settings=settings)
            hermes = Mock(ask=Mock(return_value="Não consigo abrir sites"))
            app = LuffyConversation(hermes, SQLiteMemoryStore(Path(folder) / "memory.sqlite3"),
                                    identity="Luffy", voice=True, skills=coordinator)
            recorder = Mock(record_until=Mock(return_value=AudioClip(b"\x01\x00", 16000)))
            stt = Mock(transcribe=Mock(return_value=(
                "E é man, você já está preparado, já abri o YouTube pra mim?")))
            tts = Mock(synthesize=Mock(return_value=AudioClip(b"\x01\x00", 22050)))
            player = Mock()
            voice = VoiceConversation(recorder, stt, app, tts, player, "modelo", lambda state: None)
            with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                    Status.SUCCESS, "site.known", "Abertura solicitada.")) as opened:
                voice.turn(lambda: None)
            opened.assert_called_once()
            player.play.assert_called_once()
            hermes.ask.assert_not_called()


if __name__ == "__main__":
    unittest.main()
