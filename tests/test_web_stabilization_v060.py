"""Regressoes de intencao, fontes, cooldown e sintese local da v0.6.0."""
from datetime import datetime, timezone
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from personal_ai.conversation import LuffyConversation, _technical_suggestion
from personal_ai.http import LocalAPIError
from personal_ai.planner import LMStudioToolPlanner, Plan, PlanningInput
from personal_ai.skills.catalog import build_coordinator
from personal_ai.skills.settings import SkillSettings
from personal_ai.web import (LMStudioWebSynthesizer, PublicResearchProvider,
                             ResearchRequest, Source, WebError, WebResearch,
                             _brand_phrase_in_title, _credible_match_report,
                             _low_signal_result,
                             structured_answer, validate_sources)


class IntentTests(TestCase):
    def _plan(self, message, topic, query):
        skills = build_coordinator(audit=Mock(), settings=SkillSettings({}, {}, None))
        response = {"choices": [{"message": {"tool_calls": [{"function": {
            "name": "research_public_web", "arguments": json.dumps({
                "query": query, "topic": topic})}}]}, "finish_reason": "tool_calls"}]}
        with patch("personal_ai.planner.json_request", return_value=response):
            result = LMStudioToolPlanner("http://127.0.0.1:1234/v1").plan(PlanningInput(
                message, "qwen/qwen3.5-9b", skills.registry, frozenset(), None, True, None))
        self.assertIsNone(skills.last_request)
        return result

    def test_bitcoin_news_overrides_finance_topic(self):
        plan = self._plan("Quais são as últimas notícias do Bitcoin?", "finance", "Bitcoin")
        self.assertEqual(plan.decision, "research")
        self.assertEqual(plan.research.topic, "news")

    def test_price_request_overrides_news_topic(self):
        plan = self._plan("Quanto está o Bitcoin hoje?", "news", "Bitcoin")
        self.assertEqual(plan.research.topic, "finance")

    def test_news_about_price_is_still_news(self):
        plan = self._plan("Quais as notícias sobre o preço do Bitcoin?", "finance", "Bitcoin")
        self.assertEqual(plan.research.topic, "news")


class ProviderTests(TestCase):
    def test_sports_reformulates_once_then_uses_home_result(self):
        provider = PublicResearchProvider(Mock())
        provider._bing_news = Mock(return_value=[])
        provider._sportsdb = Mock(return_value=[Source(
            "S1", "Jogo em casa", "https://example.org/", "Resultado parcial", "2026-01-01")])
        provider._news = Mock()
        result = provider.search(ResearchRequest("resultado do Corinthians", "sports"))
        self.assertEqual(len(result), 1)
        self.assertEqual(provider._bing_news.call_count, 2)
        self.assertEqual(provider._bing_news.call_args_list[1].args[0],
                         "Corinthians resultado")
        provider._sportsdb.assert_called_once_with("Corinthians")
        provider._news.assert_not_called()

    def test_last_match_prefers_partial_structured_source(self):
        provider = PublicResearchProvider(Mock())
        provider._sportsdb = Mock(return_value=[Source(
            "S1", "Jogo em casa", "https://example.org/", "Resultado parcial", "2026-01-01")])
        provider._bing_news = Mock(return_value=[])
        provider.search(ResearchRequest("último jogo do Corinthians", "sports"))
        provider._sportsdb.assert_called_once_with("Corinthians")
        provider._bing_news.assert_not_called()

    def test_gdelt_timeout_enters_session_cooldown(self):
        events = []
        provider = PublicResearchProvider(Mock(), trace=lambda event, data: events.append((event, data)))
        provider._bing_news = Mock(return_value=[])
        provider._sportsdb = Mock(return_value=[])
        provider._news = Mock(side_effect=WebError("timeout", stage="network",
                                                  code="TimeoutError"))
        with self.assertRaises(WebError):
            provider.search(ResearchRequest("Corinthians", "sports"))
        self.assertEqual(provider.search(ResearchRequest("Corinthians", "sports")), [])
        provider._news.assert_called_once()
        self.assertTrue(any(data.get("provider") == "gdelt" and data.get("status") == "cooldown"
                            for _, data in events))

    def test_sportsdb_source_is_partial_and_validated(self):
        team = {"teams": [{"strTeam": "Equipe Azul", "idTeam": "1234"}]}
        game = {"results": [{"strHomeTeam": "Equipe Azul", "strAwayTeam": "Equipe Verde",
                             "intHomeScore": "2", "intAwayScore": "1", "dateEvent": "2026-11-29",
                             "strStatus": "FT"}]}
        client = Mock(get=Mock(side_effect=[(json.dumps(team).encode(), "application/json"),
                                           (json.dumps(game).encode(), "application/json")]))
        sources = PublicResearchProvider(client)._sportsdb("Equipe Azul")
        self.assertEqual(len(sources), 1)
        validate_sources(sources)
        answer = structured_answer("ultimo jogo", sources[0])
        self.assertIn("jogos fora", answer)
        self.assertIn("nao consigo confirmar", answer)
        self.assertIn("[S1]", answer)

    def test_sportsdb_rejects_unmatched_or_unfinished_game(self):
        team = {"teams": [{"strTeam": "Equipe Vermelha", "idTeam": "1234"}]}
        client = Mock(get=Mock(return_value=(json.dumps(team).encode(), "application/json")))
        self.assertEqual(PublicResearchProvider(client)._sportsdb("Equipe Azul"), [])
        client.get.assert_called_once()

    def test_wikipedia_rejects_unrelated_results(self):
        rows = {"query": {"search": [
            {"title": "Estudio de musica", "snippet": "Sobre producao musical"},
            {"title": "Televisao", "snippet": "Um estudio de televisao"}]}}
        client = Mock(get=Mock(return_value=(json.dumps(rows).encode(), "application/json")))
        self.assertEqual(PublicResearchProvider(client)._general("LEM Estudio"), [])

    def test_unsupported_software_uses_general_search(self):
        provider = PublicResearchProvider(Mock())
        provider._software = Mock(return_value=[])
        source = Source("S1", "Programa", "https://example.org/", "Documentacao",
                        "2026-01-01")
        provider._mwmbl = Mock(return_value=[source])
        provider._general = Mock()
        self.assertEqual(provider.search(ResearchRequest("programa novo", "software")),
                         [source])
        provider._mwmbl.assert_called_once_with("programa novo")
        provider._general.assert_not_called()

    def test_general_search_retries_once_with_public_subject(self):
        provider = PublicResearchProvider(Mock())
        source = Source("S1", "Produto", "https://example.org/", "Descricao",
                        "2026-01-01")
        provider._mwmbl = Mock(side_effect=[[], [source]])
        provider._general = Mock()
        found = provider.search(ResearchRequest("o que e Produto", "general"))
        self.assertEqual(found, [source])
        self.assertEqual([call.args[0] for call in provider._mwmbl.call_args_list],
                         ["o que e Produto", "Produto"])
        provider._general.assert_not_called()

    def test_sports_prediction_and_forum_are_not_match_evidence(self):
        self.assertFalse(_credible_match_report(
            "https://example.org/news", "IA crava o resultado do jogo",
            "Corinthians pode vencer por 3 a 1"))
        self.assertFalse(_credible_match_report(
            "https://example.org/forum/123", "Equipe vence por 3 a 1", "Opiniao"))
        self.assertFalse(_credible_match_report(
            "https://example.org/proximo-jogo", "Treinador prepara a equipe",
            "O ultimo jogo terminou em 3 a 1"))
        self.assertTrue(_credible_match_report(
            "https://example.org/sports/match", "Equipe venceu por 3 a 1", "Fim de jogo"))

    def test_short_acronym_requires_complete_brand_in_title(self):
        self.assertFalse(_brand_phrase_in_title("LM Studio", "StudioCanal"))
        self.assertTrue(_brand_phrase_in_title("LM Studio", "LM Studio official site"))
        self.assertTrue(_brand_phrase_in_title("NASA Artemis", "Artemis II NASA"))

    def test_general_search_skips_project_work_lists(self):
        self.assertTrue(_low_signal_result("Raycast", "https://github.com/raycast/utils/pulls"))
        self.assertTrue(_low_signal_result("Raycast", "https://github.com/raycast/utils/issues/1"))
        self.assertFalse(_low_signal_result("Raycast pull requests",
                                            "https://github.com/raycast/utils/pulls"))
        self.assertFalse(_low_signal_result("Raycast", "https://www.raycast.com/"))
        rows = {"results": [{"url": "https://github.com/raycast/utils/pulls",
                             "title": "Raycast utils pulls", "content": "Raycast"},
                            {"url": "https://www.raycast.com/",
                             "title": "Raycast", "content": "App launcher"}]}
        client = Mock(get=Mock(return_value=(json.dumps(rows).encode(), "application/json")))
        result = PublicResearchProvider(client)._mwmbl("Raycast")
        self.assertEqual([source.url for source in result], ["https://www.raycast.com/"])


class SynthesisTests(TestCase):
    def setUp(self):
        self.source = Source("S1", "LM Studio", "https://lmstudio.ai/",
                             "Executa modelos locais", datetime.now(timezone.utc).isoformat())

    def test_native_synthesis_is_local_stateless_and_tool_free(self):
        reply = {"output": [{"type": "message", "content": "Executa modelos locais [S1]."}]}
        with patch("personal_ai.web.json_request", return_value=reply) as call:
            result = LMStudioWebSynthesizer("http://127.0.0.1:1234/v1").synthesize(
                "O que é?", [self.source], "qwen/qwen3.5-9b", "general")
        self.assertIn("[S1]", result)
        self.assertEqual(call.call_args.args[0], "http://127.0.0.1:1234/api/v1/chat")
        payload = call.call_args.kwargs["payload"]
        self.assertEqual(payload["reasoning"], "off")
        self.assertEqual(payload["integrations"], [])
        self.assertFalse(payload["store"])
        self.assertLessEqual(payload["max_output_tokens"], 320)
        self.assertNotIn(self.source.url, payload["input"])

    def test_native_synthesis_rejects_tool_call_and_empty_answer(self):
        synthesizer = LMStudioWebSynthesizer("http://127.0.0.1:1234/v1")
        for output in ([{"type": "tool_call", "tool": "run"}],
                       [{"type": "message", "content": ""}]):
            with self.subTest(output=output), patch("personal_ai.web.json_request",
                                                     return_value={"output": output}):
                with self.assertRaises(WebError):
                    synthesizer.synthesize("Pergunta", [self.source], "qwen", "general")

    def test_synthesis_failure_shows_only_recovered_titles(self):
        provider = Mock(name="provider", search=Mock(return_value=[self.source]))
        provider.name = "mock"
        skills = build_coordinator(audit=Mock(), settings=SkillSettings({}, {}, None))
        hermes = Mock()
        app = LuffyConversation(
            hermes, Mock(list=Mock(return_value=[])), identity="Luffy", skills=skills,
            planner=Mock(plan=Mock(return_value=Plan("research", research=ResearchRequest(
                "LM Studio", "general")))), web=WebResearch(provider, enabled=True),
            web_synthesizer=Mock(synthesize=Mock(side_effect=LocalAPIError("timeout"))))
        answer = app.ask("O que é LM Studio?", "qwen", session_id="s")
        self.assertIn("síntese local falhou", answer)
        self.assertIn("LM Studio", answer)
        self.assertIn("https://lmstudio.ai/", answer)
        self.assertNotIn("Executa modelos locais", answer.split("Fontes:")[0])
        hermes.ask.assert_not_called()
        self.assertIsNone(skills.last_request)

    def test_latest_match_news_alone_does_not_assert_last_match(self):
        source = Source("S1", "Equipe venceu Rival por 2 a 1", "https://example.org/match",
                        "Partida recente", datetime.now(timezone.utc).isoformat())
        provider = Mock(name="provider", search=Mock(return_value=[source]))
        provider.name = "mock"
        synth = Mock()
        app = LuffyConversation(
            Mock(), Mock(list=Mock(return_value=[])), identity="Luffy",
            skills=build_coordinator(audit=Mock(), settings=SkillSettings({}, {}, None)),
            planner=Mock(plan=Mock(return_value=Plan("research", research=ResearchRequest(
                "último jogo Equipe", "sports")))),
            web=WebResearch(provider, enabled=True), web_synthesizer=synth)
        answer = app.ask("Qual foi o último jogo da Equipe?", "qwen", session_id="s")
        self.assertIn("não confirmam qual foi o último jogo", answer)
        self.assertIn("https://example.org/match", answer)
        synth.synthesize.assert_not_called()

    def test_transcription_suggestion_requires_separate_user_confirmation(self):
        provider = Mock(name="provider", search=Mock(side_effect=[[], [self.source]]))
        provider.name = "mock"
        skills = build_coordinator(audit=Mock(), settings=SkillSettings({}, {}, None))
        app = LuffyConversation(
            Mock(), Mock(list=Mock(return_value=[])), identity="Luffy", skills=skills,
            planner=Mock(plan=Mock(return_value=Plan("research", research=ResearchRequest(
                "LEM Estudio", "general")))), web=WebResearch(provider, enabled=True),
            web_synthesizer=Mock(synthesize=Mock(return_value="Executa modelos locais [S1].")))
        self.assertEqual(_technical_suggestion("LEM Estudio"), "lm studio")
        first = app.ask("Pesquisa na internet o que é LEM Estúdio.", "qwen", session_id="s")
        self.assertIn("Você quis dizer lm studio", first)
        provider.search.assert_called_once()
        second = app.ask("sim", "qwen", session_id="s")
        self.assertIn("[S1]", second)
        self.assertEqual(provider.search.call_args.args[0].query, "lm studio")
        self.assertIsNone(skills.last_request)

    def test_transcription_suggestion_is_not_shared_between_sessions(self):
        provider = Mock(name="provider", search=Mock(return_value=[]))
        provider.name = "mock"
        app = LuffyConversation(
            Mock(ask=Mock(return_value="ok")), Mock(list=Mock(return_value=[])),
            skills=build_coordinator(audit=Mock(), settings=SkillSettings({}, {}, None)),
            planner=Mock(plan=Mock(return_value=Plan("research", research=ResearchRequest(
                "LEM Estudio", "general")))), web=WebResearch(provider, enabled=True))
        app.ask("Pesquise LEM Estudio", "qwen", session_id="a")
        self.assertIn("a", app.research_pending)
        self.assertNotIn("b", app.research_pending)
