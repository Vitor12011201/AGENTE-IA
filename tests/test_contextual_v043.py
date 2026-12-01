"""Busca musical relevante e correções ligadas apenas à sessão atual."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from personal_ai.audio import AudioClip
from personal_ai.config import ROOT
from personal_ai.conversation import LuffyConversation
from personal_ai.memory import SQLiteMemoryStore
from personal_ai.skills.actions import search_youtube
from personal_ai.skills.catalog import build_coordinator
from personal_ai.skills.core import ActivityLog, Result, Status
from personal_ai.skills.settings import SkillSettings
from personal_ai.voice import VoiceConversation


class ContextualActionTests(unittest.TestCase):
    def setUp(self):
        base = ROOT / "data" / "test-temp"
        base.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.hermes = Mock(ask=Mock(return_value="Resposta convencional."))
        self.events = []
        self.coordinator = build_coordinator(
            audit=ActivityLog(folder / "audit.sqlite3"),
            settings=SkillSettings({"youtube": "https://www.youtube.com/"}, {}, None))
        self.app = LuffyConversation(self.hermes, SQLiteMemoryStore(folder / "memory.sqlite3"),
                                     identity="Luffy", skills=self.coordinator,
                                     trace=lambda event, details: self.events.append((event, details)))

    def _music_patches(self, videos):
        return (patch("personal_ai.skills.catalog.resolve_yt_dlp", return_value=Path("C:/yt-dlp.exe")),
                patch("personal_ai.skills.catalog.search_youtube", side_effect=videos),
                patch("personal_ai.skills.catalog.open_url", return_value=Result(
                    Status.SUCCESS, "music.youtube", "Abertura solicitada.")))

    def test_correction_replaces_artist_and_deduplicates_transcription(self):
        patches = self._music_patches([
            ("MC Ryan - Música", "https://www.youtube.com/watch?v=aaaaaaaaaaa"),
            ("MC Paiva - Música", "https://www.youtube.com/watch?v=bbbbbbbbbbb")])
        with patches[0], patches[1] as searched, patches[2]:
            self.app.ask("Toca MC Ryan", "modelo", session_id="s1")
            answer = self.app.ask("Mano, eu falei MC Paiva, MC Paiva, alguma música dele.",
                                  "modelo", session_id="s1")
        self.assertEqual([call.args[0] for call in searched.call_args_list], ["MC Ryan", "MC Paiva"])
        self.assertIn("MC Paiva", answer)
        self.assertIn("action_context", [event for event, _ in self.events])
        self.hermes.ask.assert_not_called()

    def test_short_correction_and_another_excludes_previous_video(self):
        patches = self._music_patches([
            ("MC Ryan", "https://www.youtube.com/watch?v=aaaaaaaaaaa"),
            ("MC Paiva", "https://www.youtube.com/watch?v=bbbbbbbbbbb"),
            ("Outra do MC Paiva", "https://www.youtube.com/watch?v=ccccccccccc")])
        with patches[0], patches[1] as searched, patches[2]:
            self.app.ask("Toca MC Ryan", "modelo", session_id="s1")
            self.app.ask("Não, eu falei MC Paiva.", "modelo", session_id="s1")
            self.app.ask("Procura outra música dele.", "modelo", session_id="s1")
        self.assertEqual(searched.call_args_list[1].args[0], "MC Paiva")
        self.assertEqual(searched.call_args_list[2].kwargs["exclude_ids"], ("bbbbbbbbbbb",))

    def test_this_one_no_play_another_and_repeated_artist_input(self):
        patches = self._music_patches([
            ("MC Paiva", "https://www.youtube.com/watch?v=aaaaaaaaaaa"),
            ("Outra do MC Paiva", "https://www.youtube.com/watch?v=bbbbbbbbbbb")])
        with patches[0], patches[1] as searched, patches[2]:
            self.app.ask("Toca MC Paiva, MC Paiva", "modelo", session_id="s1")
            self.app.ask("Essa não, coloca outra.", "modelo", session_id="s1")
        self.assertEqual(searched.call_args_list[0].args[0], "MC Paiva")
        self.assertEqual(searched.call_args_list[1].kwargs["exclude_ids"], ("aaaaaaaaaaa",))

    def test_another_retry_and_app_correction(self):
        with patch("personal_ai.skills.catalog.open_app", return_value=Result(
                Status.SUCCESS, "app.open", "Aplicativo iniciado.")) as opened:
            self.app.ask("Abre a calculadora", "modelo", session_id="s1")
            self.app.ask("Eu quis dizer a Steam.", "modelo", session_id="s1")
            self.app.ask("Tenta novamente.", "modelo", session_id="s1")
        self.assertEqual([call.args[0] for call in opened.call_args_list],
                         ["calculator", "steam", "steam"])
        self.hermes.ask.assert_not_called()

    def test_change_of_subject_negation_and_session_isolation(self):
        with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                Status.SUCCESS, "site.known", "Abertura solicitada.")) as opened:
            self.app.ask("Abre o YouTube", "modelo", session_id="s1")
            answer = self.app.ask("Eu quis dizer a Steam", "modelo", session_id="s2")
            self.assertIn("ação anterior", answer)
            self.app.ask("Como você está?", "modelo", session_id="s1")
            self.assertIn("ação anterior", self.app.ask("Tenta novamente.", "modelo",
                                                         session_id="s1"))
            self.app.ask("Abre o YouTube", "modelo", session_id="s1")
            self.assertIn("cancelada", self.app.ask("Cancelar", "modelo", session_id="s1"))
            self.assertIn("ação anterior", self.app.ask("Tenta novamente.", "modelo",
                                                         session_id="s1"))
            self.app.ask("Não abra o YouTube", "modelo", session_id="s1")
        self.assertEqual(opened.call_count, 2)
        self.assertEqual(self.hermes.ask.call_count, 2)

    def test_retry_of_explicit_url_requires_fresh_confirmation(self):
        with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                Status.SUCCESS, "site.url", "Abertura solicitada.")) as opened:
            self.app.ask("Abre https://example.com/", "modelo", session_id="s1")
            self.assertEqual(self.app.last_skill_result.status, Status.PENDING)
            self.assertEqual(self.coordinator.pending[0].identifier, "site.url")
            self.app.ask("confirmar acao", "modelo", session_id="s1")
            self.assertEqual(opened.call_count, 1)
            self.app.ask("Tenta novamente.", "modelo", session_id="s1")
            self.assertEqual(self.app.last_skill_result.status, Status.PENDING)
            self.assertEqual(opened.call_count, 1)

    def test_voice_correction_uses_same_context(self):
        self.app.voice = True
        recorder = Mock(record_until=Mock(return_value=AudioClip(b"\x01\x00", 16000)))
        stt = Mock(transcribe=Mock(side_effect=["Toca MC Ryan", "Não, eu falei MC Paiva."]))
        tts = Mock(synthesize=Mock(return_value=AudioClip(b"\x01\x00", 22050)))
        player = Mock()
        voice = VoiceConversation(recorder, stt, self.app, tts, player, "modelo")
        patches = self._music_patches([
            ("MC Ryan", "https://www.youtube.com/watch?v=aaaaaaaaaaa"),
            ("MC Paiva", "https://www.youtube.com/watch?v=bbbbbbbbbbb")])
        with patches[0], patches[1] as searched, patches[2]:
            voice.turn(lambda: None)
            voice.turn(lambda: None)
        self.assertEqual([call.args[0] for call in searched.call_args_list], ["MC Ryan", "MC Paiva"])
        self.assertEqual(player.play.call_count, 2)
        self.hermes.ask.assert_not_called()


class MusicSelectionTests(unittest.TestCase):
    def test_dotted_initials_search_and_match_same_artist(self):
        completed = subprocess.CompletedProcess([], 0, json.dumps({"entries": [
            {"id": "aaaaaaaaaaa", "title": "Paiva - Entrevista", "channel": "Podcast"},
            {"id": "bbbbbbbbbbb", "title": "MC Paiva - Faixa Oficial",
             "channel": "MC Paiva"}]}), "")
        with patch("personal_ai.skills.actions.subprocess.run", return_value=completed) as run:
            result = search_youtube("M.C. Paiva", Path("C:/yt-dlp.exe"), music=True)
        self.assertEqual(run.call_args.args[0][-1], "ytsearch10:MC Paiva música")
        self.assertEqual(result[1], "https://www.youtube.com/watch?v=bbbbbbbbbbb")

    def _search(self, entries, *, exclude_ids=()):
        completed = subprocess.CompletedProcess([], 0, json.dumps({"entries": entries}), "")
        events = []
        with patch("personal_ai.skills.actions.subprocess.run", return_value=completed) as run:
            result = search_youtube("MC Paiva", Path("C:/yt-dlp.exe"), music=True,
                                    exclude_ids=exclude_ids,
                                    trace=lambda event, details: events.append((event, details)))
        args = run.call_args.args[0]
        self.assertIn("--ignore-config", args)
        self.assertIn("--no-download", args)
        self.assertEqual(args[-1], "ytsearch10:MC Paiva música")
        return result, events

    def test_rejects_irrelevant_first_result_and_ranks_music(self):
        result, events = self._search([
            {"id": "aaaaaaaaaaa", "title": "MONTE SEU TIME DOS SONHOS #quiz #macaquiz",
             "channel": "Macaquiz"},
            {"id": "bbbbbbbbbbb", "title": "MC Paiva - Entrevista", "channel": "Podcast"},
            {"id": "ccccccccccc", "title": "MC Paiva - Fala na Cara", "channel": "Love Funk"},
            {"id": "ddddddddddd", "title": "Baby - MC Paiva (Clipe Oficial)", "channel": "Mc Paiva ZS"},
        ])
        self.assertEqual(result[1], "https://www.youtube.com/watch?v=ddddddddddd")
        candidates = next(details["candidates"] for event, details in events if event == "music_candidates")
        self.assertEqual(candidates[0]["reason"], "missing_artist_terms")
        self.assertEqual(candidates[1]["reason"], "non_music_content")
        self.assertEqual(next(details for event, details in events if event == "music_selected")["id"],
                         "ddddddddddd")

    def test_no_relevant_result_and_exclusion(self):
        result, _ = self._search([{"id": "aaaaaaaaaaa", "title": "Quiz de futebol",
                                   "channel": "Macaquiz"}])
        self.assertIsNone(result)
        result, events = self._search([
            {"id": "bbbbbbbbbbb", "title": "MC Paiva - Música 1", "channel": "Mc Paiva ZS"},
            {"id": "ccccccccccc", "title": "MC Paiva - Música 2", "channel": "Mc Paiva ZS"},
        ], exclude_ids=("bbbbbbbbbbb",))
        self.assertEqual(result[1], "https://www.youtube.com/watch?v=ccccccccccc")
        self.assertEqual(next(d for e, d in events if e == "music_candidates")["candidates"][0]["reason"],
                         "previous_video")


if __name__ == "__main__":
    unittest.main()
