"""Contratos do planejador e do fluxo completo, sem efeitos externos."""
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import Mock, patch

from personal_ai.conversation import LuffyConversation
from personal_ai.planner import LMStudioToolPlanner, Plan, PlanningInput
from personal_ai.skills.catalog import build_coordinator
from personal_ai.skills.core import Request, Result, Status
from personal_ai.skills.settings import SkillSettings
from personal_ai.skills.context import ActionContext
from personal_ai.config import Settings
from personal_ai.http import LocalAPIError
from personal_ai.models import LMStudioCatalog, LocalModel, save_model_selection
from personal_ai.launcher import ensure_lmstudio, run_with_gateway
from personal_ai.prepare import prepare
from personal_ai.cli import main
from personal_ai.voice import VoiceConversation, State


class PlannerTests(TestCase):
    def setUp(self):
        self.sites = {"youtube": "https://www.youtube.com/",
                      "facebook": "https://www.facebook.com/"}
        self.skills = build_coordinator(audit=Mock(),
                                        settings=SkillSettings(self.sites, {}, None))
        self.hermes = Mock(ask=Mock(return_value="Resposta convencional."))
        self.planner = Mock(plan=Mock(return_value=Plan("conversation")))
        self.memory = Mock(list=Mock(return_value=[]))
        self.app = LuffyConversation(self.hermes, self.memory, identity="Luffy",
                                     skills=self.skills, planner=self.planner)

    def test_isolated_repeated_entity_needs_fresh_user_answer(self):
        with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                Status.SUCCESS, "site.known", "Abertura solicitada.")) as opened:
            self.assertIn("Quer que", self.app.ask("Mano, Facebook, Facebook, Facebook.",
                                                   "gemma", session_id="s1"))
            opened.assert_not_called()
            self.app.ask("sim", "gemma", session_id="s2")
            opened.assert_not_called()
            self.assertEqual(self.app.ask("sim", "gemma", session_id="s1"),
                             "Abertura solicitada.")
            self.assertEqual(opened.call_count, 1)
            self.app.ask("sim", "gemma", session_id="s1")
            self.assertEqual(opened.call_count, 1)

    def test_negation_cancels_pending_intent(self):
        with patch("personal_ai.skills.catalog.open_url") as opened:
            self.app.ask("Facebook", "gemma", session_id="s")
            self.assertIn("não vou abrir", self.app.ask("não", "gemma", session_id="s"))
            opened.assert_not_called()

    def test_expired_intent_cannot_execute(self):
        with patch("personal_ai.skills.catalog.open_url") as opened:
            with patch("personal_ai.conversation.time.monotonic", return_value=10):
                self.app.ask("Facebook", "gemma", session_id="s")
            with patch("personal_ai.conversation.time.monotonic", return_value=200):
                self.app.ask("sim", "gemma", session_id="s")
        opened.assert_not_called()

    def test_none_route_reaches_planner_then_registered_executor(self):
        self.planner.plan.return_value = Plan("action", Request("site.known", {"site": "youtube"}))
        with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                Status.SUCCESS, "site.known", "Abertura solicitada.")) as opened:
            answer = self.app.ask("Você consegue abrir o YouTube pra mim?",
                                  "gemma", session_id="s")
        self.assertEqual(answer, "Abertura solicitada.")
        opened.assert_called_once()
        self.hermes.ask.assert_not_called()

    def test_invalid_proposal_clarifies_without_execution(self):
        self.planner.plan.return_value = Plan("clarify", question="Qual site você quer abrir?")
        with patch("personal_ai.skills.catalog.open_url") as opened:
            answer = self.app.ask("Abre esse site para mim", "gemma", session_id="s")
        self.assertEqual(answer, "Qual site você quer abrir?")
        opened.assert_not_called()
        self.hermes.ask.assert_not_called()

    def test_conversation_uses_hermes_session(self):
        answer = self.app.ask("Oi, tudo bem?", "gemma", session_id="sessao")
        self.assertEqual(answer, "Resposta convencional.")
        self.assertEqual(self.hermes.ask.call_args.kwargs["session_id"], "sessao")

    def _plan(self, name, args, message="Você consegue abrir o YouTube pra mim?"):
        response = {"choices": [{"message": {"tool_calls": [{"function": {
            "name": name, "arguments": json.dumps(args)}}]}, "finish_reason": "tool_calls"}]}
        with patch("personal_ai.planner.json_request", return_value=response):
            return LMStudioToolPlanner("http://127.0.0.1:1234/v1").plan(PlanningInput(
                message, "gemma", self.skills.registry, frozenset(self.sites)))

    def test_valid_tool_proposal_stays_structured(self):
        result = self._plan("site_known", {"site": "youtube"})
        self.assertEqual(result.decision, "action")
        self.assertEqual(result.request, Request("site.known", {"site": "youtube"}))

    def test_unknown_tool_and_ungrounded_target_fail_closed(self):
        self.assertEqual(self._plan("terminal_exec", {"command": "dir"}).decision, "clarify")
        self.assertEqual(self._plan("site_known", {"site": "facebook"}).decision, "clarify")

    def test_extra_parameters_fail_closed(self):
        self.assertEqual(self._plan("site_known", {"site": "youtube", "command": "dir"}).decision,
                         "clarify")

    def test_previous_music_is_not_authority_for_unrelated_turn(self):
        previous = ActionContext("music.youtube", "Coloca música do MC Paiva",
                                 {"term": "MC Paiva"},
                                 Result(Status.SUCCESS, "music.youtube", "synthetic"),
                                 "SUCCESS", 0)
        response = {"choices": [{"message": {"tool_calls": [{"function": {
            "name": "music_youtube", "arguments": '{"term":"MC Paiva"}'}}]}}]}
        with patch("personal_ai.planner.json_request", return_value=response):
            result = LMStudioToolPlanner("http://127.0.0.1:1234/v1").plan(PlanningInput(
                "Oi, tudo bem?", "gemma", self.skills.registry,
                frozenset(self.sites), previous))
        self.assertEqual(result.decision, "clarify")

    def test_new_artist_does_not_inherit_another_video_hint(self):
        previous = ActionContext("music.youtube", "Toca MC Ryan", {"term": "MC Ryan"},
                                 Result(Status.SUCCESS, "music.youtube", "synthetic"),
                                 "SUCCESS", 0)
        response = {"choices": [{"message": {"tool_calls": [{"function": {
            "name": "music_youtube", "arguments": '{"term":"MC Hariel","variant":"another"}'
        }}]}}]}
        with patch("personal_ai.planner._specs", return_value={
                 "music_youtube": ("music.youtube", {})}), \
             patch("personal_ai.planner.json_request", return_value=response):
            plan = LMStudioToolPlanner("http://127.0.0.1:1234/v1").plan(PlanningInput(
                "Agora uma do MC Hariel.", "qwen", self.skills.registry,
                frozenset(self.sites), previous))
        self.assertEqual(plan.decision, "action")
        self.assertEqual(plan.request, Request("music.youtube", {"term": "MC Hariel"}))

    def test_multiple_calls_fail_closed(self):
        response = {"choices": [{"message": {"tool_calls": [
            {"function": {"name": "site_known", "arguments": '{"site":"youtube"}'}},
            {"function": {"name": "site_known", "arguments": '{"site":"facebook"}'}}]}}]}
        with patch("personal_ai.planner.json_request", return_value=response):
            result = LMStudioToolPlanner("http://127.0.0.1:1234/v1").plan(PlanningInput(
                "Abre YouTube", "gemma", self.skills.registry, frozenset(self.sites)))
        self.assertEqual(result.decision, "clarify")

    def test_backend_error_fails_closed(self):
        with patch("personal_ai.planner.json_request", side_effect=LocalAPIError("offline")):
            result = LMStudioToolPlanner("http://127.0.0.1:1234/v1").plan(PlanningInput(
                "Abre YouTube", "gemma", self.skills.registry, frozenset(self.sites)))
        self.assertEqual(result.decision, "clarify")

    def test_unambiguous_information_question_skips_model_planner(self):
        with patch("personal_ai.planner.json_request") as request:
            result = LMStudioToolPlanner("http://127.0.0.1:1234/v1").plan(PlanningInput(
                "Para que serve a memória RAM?", "qwen", self.skills.registry,
                frozenset(self.sites)))
        self.assertEqual(result.decision, "conversation")
        request.assert_not_called()

    def test_permission_confirmation_does_not_cross_sessions(self):
        with patch("personal_ai.skills.catalog.open_url") as opened:
            self.assertIn("Confirme", self.app.ask("Abre https://example.com/",
                                                   "gemma", session_id="s1"))
            self.app.ask("confirmar acao", "gemma", session_id="s2")
            opened.assert_not_called()
            self.assertIsNone(self.skills.pending)

    def test_voice_uses_same_planner_and_executor(self):
        self.planner.plan.return_value = Plan("action", Request("folder.open", {"folder": "documents"}))
        recorder = Mock(record_until=Mock(return_value=b"audio"))
        stt = Mock(transcribe=Mock(return_value="Me leva à pasta Documentos."))
        tts = Mock(synthesize=Mock(return_value=Mock(empty=True)))
        player = Mock()
        states = []
        voice = VoiceConversation(recorder, stt, self.app, tts, player, "gemma", states.append)
        voice.session_id = "voice-session"
        with patch("personal_ai.skills.catalog.open_folder", return_value=Result(
                Status.SUCCESS, "folder.open", "Pasta solicitada.")) as opened:
            transcript, answer = voice.turn(lambda: None)
        self.assertEqual(transcript, "Me leva à pasta Documentos.")
        self.assertEqual(answer, "Pasta solicitada.")
        self.assertIn(State.SPEAKING, states)
        opened.assert_called_once()
        self.hermes.ask.assert_not_called()

    def test_private_model_selection_preserves_other_role(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "models.toml"
            save_model_selection("planner", "qwen/qwen3", path)
            save_model_selection("conversation", "google/gemma", path)
            import tomllib
            with path.open("rb") as file:
                selected = tomllib.load(file)["models"]
        self.assertEqual(selected, {"planner_id": "qwen/qwen3",
                                    "conversation_id": "google/gemma"})

    def test_model_probe_checks_real_tool_shape(self):
        tool_response = {"choices": [{"message": {"tool_calls": [{"function": {
            "name": "report_probe", "arguments": '{"value":"ok"}'}}]}}]}
        json_response = {"choices": [{"message": {"content": '{"value":"ok"}'}}]}
        catalog = LMStudioCatalog("http://127.0.0.1:1234/v1")
        with patch.object(catalog, "available_ids", return_value=["gemma"]), \
             patch.object(catalog, "loaded_contexts", return_value={"gemma": 65536}), \
             patch("personal_ai.models.json_request", side_effect=[tool_response, json_response]):
            self.assertEqual(catalog.probe_capabilities("gemma"),
                             {"tool_calling": True, "json_schema": True})

    def test_model_probe_rejects_unloaded_model(self):
        catalog = LMStudioCatalog("http://127.0.0.1:1234/v1")
        with patch.object(catalog, "available_ids", return_value=["qwen"]), \
             patch.object(catalog, "loaded_contexts", return_value={}):
            with self.assertRaises(ValueError):
                catalog.probe_capabilities("qwen")

    def test_assisted_start_fails_closed_without_opt_in(self):
        settings = Settings("http://127.0.0.1:1234/v1", "gemma", "", 65536,
                            "http://127.0.0.1:8765/v1", "personal-ai", 8765)
        with patch("personal_ai.launcher.LMStudioCatalog") as catalog:
            catalog.return_value.available_ids.side_effect = LocalAPIError("offline")
            with self.assertRaises(RuntimeError):
                ensure_lmstudio(settings)

    def test_assisted_start_reuses_loaded_model(self):
        settings = Settings("http://127.0.0.1:1234/v1", "gemma", "", 65536,
                            "http://127.0.0.1:8765/v1", "personal-ai", 8765)
        with patch("personal_ai.launcher.LMStudioCatalog") as catalog, \
             patch("personal_ai.launcher.subprocess.run") as process:
            catalog.return_value.available_ids.return_value = ["gemma"]
            catalog.return_value.select.return_value = LocalModel("gemma", 65536)
            self.assertEqual(ensure_lmstudio(settings).identifier, "gemma")
        process.assert_not_called()

    def test_model_switch_preserves_existing_isolated_profile_files(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Mock(profile_home=Path(folder), lmstudio_url="http://127.0.0.1:1234/v1",
                            context_length=65536, api_port=8765)
            catalog = Mock()
            catalog.available_ids.return_value = ["google/gemma-4-e2b", "qwen/qwen3-4b-2507"]
            catalog.select.side_effect = [LocalModel("google/gemma-4-e2b", 65536),
                                          LocalModel("qwen/qwen3-4b-2507", 65536)]
            with patch("personal_ai.prepare.shutil.which", return_value="hermes"):
                prepare(settings, catalog)
                before = {name: (Path(folder) / name).read_bytes()
                          for name in ("config.yaml", ".env", "SOUL.md")}
                prepare(settings, catalog)
            self.assertEqual(before, {name: (Path(folder) / name).read_bytes()
                                      for name in before})

    def test_existing_gateway_waits_for_toolset_endpoint_without_second_process(self):
        settings = Settings("http://127.0.0.1:1234/v1", "gemma", "", 65536,
                            "http://127.0.0.1:8765/v1", "personal-ai", 8765)
        checks = {"toolsets": 0}

        def endpoint(url, **kwargs):
            if url.endswith("/toolsets"):
                checks["toolsets"] += 1
                if checks["toolsets"] == 1:
                    raise LocalAPIError("starting")
            return {}

        with patch("personal_ai.launcher.ensure_lmstudio"), \
             patch("personal_ai.launcher.read_profile_key", return_value="synthetic"), \
             patch("personal_ai.launcher.json_request", side_effect=endpoint), \
             patch("personal_ai.launcher.subprocess.Popen") as process:
            self.assertEqual(run_with_gateway(settings, lambda: 42, startup_timeout=2), 42)
        process.assert_not_called()

    def test_conversation_model_switch_creates_new_session_without_deleting_old(self):
        with patch("personal_ai.cli.LMStudioCatalog") as catalog, \
             patch("personal_ai.cli.save_model_selection") as save, \
             patch("personal_ai.sessions.SQLiteSessionStore") as sessions, \
             patch("builtins.print"):
            catalog.return_value.available_ids.return_value = ["google/gemma-4-e2b", "qwen/test"]
            catalog.return_value.loaded_contexts.return_value = {
                "google/gemma-4-e2b": 65536, "qwen/test": 65536}
            catalog.return_value.select.return_value = LocalModel("google/gemma-4-e2b", 65536)
            self.assertEqual(main(["models", "select", "conversation", "qwen/test"]), 0)
        save.assert_called_once_with("conversation", "qwen/test")
        sessions.return_value.new.assert_called_once_with()

    def test_planner_model_needs_verified_tool_calling(self):
        with patch("personal_ai.cli.LMStudioCatalog") as catalog, \
             patch("personal_ai.cli.save_model_selection") as save, \
             patch("builtins.print"):
            catalog.return_value.available_ids.return_value = ["google/gemma-4-e2b", "qwen/test"]
            catalog.return_value.loaded_contexts.return_value = {
                "google/gemma-4-e2b": 65536, "qwen/test": 4096}
            catalog.return_value.select.return_value = LocalModel("google/gemma-4-e2b", 65536)
            catalog.return_value.probe_capabilities.return_value = {
                "tool_calling": False, "json_schema": True}
            self.assertEqual(main(["models", "select", "planner", "qwen/test"]), 1)
        save.assert_not_called()
