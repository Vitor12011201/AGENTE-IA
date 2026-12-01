"""Fallback publico de busca, cobertura esportiva e isolamento de efeitos."""
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.parse import quote
import json

from personal_ai.conversation import LuffyConversation
from personal_ai.planner import LMStudioToolPlanner, Plan, PlanningInput
from personal_ai.skills.catalog import build_coordinator
from personal_ai.skills.settings import SkillSettings
from personal_ai.web import (PublicResearchProvider, ResearchRequest, Source, WebError,
                             WebResearch, validate_sources)


def rss_item(title, target, description, *, days=0):
    date = format_datetime(datetime.now(timezone.utc) - timedelta(days=days))
    click = "http://www.bing.com/news/apiclick.aspx?url=" + quote(target, safe="")
    return (f"<item><title>{title}</title><link>{click}</link>"
            f"<description>{description}</description><pubDate>{date}</pubDate></item>")


class FallbackTests(TestCase):
    def test_sports_feed_prefers_recent_result_and_extracts_article_url(self):
        feed = "<rss><channel>" + "".join([
            rss_item("Corinthians vence equipe antiga por 2 a 0", "https://example.org/old",
                     "Partida antiga", days=30),
            rss_item("Preparacao para proximo jogo", "https://example.org/preparation",
                     "Corinthians treina para domingo"),
            rss_item("Corinthians vence Gremio por 3 a 1", "https://example.org/recent",
                     "Partida disputada em 29 de novembro", days=2),
            rss_item("Outro clube vence", "https://example.org/other", "Nao cita o time")])
        feed += "</channel></rss>"
        client = Mock(get=Mock(return_value=(feed.encode(), "application/xml")))
        result = PublicResearchProvider(client).search(
            ResearchRequest("ultimo jogo do Corinthians", "sports"))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].url, "https://example.org/recent")
        self.assertTrue(result[0].published_at)
        self.assertFalse(result[0].event_at)
        self.assertIn("format=rss", client.get.call_args.args[0])
        validate_sources(result)

    def test_news_uses_gdelt_after_bing_network_failure(self):
        client = Mock(get=Mock(side_effect=[WebError("timeout", stage="network", code="timeout"),
                                           (json.dumps({"articles": [{
                                               "title": "Tema recente", "url": "https://example.org/a"
                                           }]}).encode(), "application/json"),
                                           (b"<html>Detalhe publico</html>", "text/html")] ))
        events = []
        result = PublicResearchProvider(client, trace=lambda e, d: events.append((e, d))).search(
            ResearchRequest("tema recente", "news"))
        self.assertEqual(result[0].url, "https://example.org/a")
        self.assertEqual(events[0][1]["provider"], "bing-news")
        self.assertEqual(events[0][1]["code"], "timeout")
        self.assertEqual(events[-1][1]["provider"], "gdelt")

    def test_empty_bing_uses_gdelt_and_both_fail_closed(self):
        provider = PublicResearchProvider(Mock())
        provider._bing_news = Mock(return_value=[])
        provider._sportsdb = Mock(return_value=[])
        provider._news = Mock(return_value=[Source("S1", "Artigo", "https://example.org/",
                                                   "Resumo", "2026-01-01")])
        self.assertEqual(len(provider.search(ResearchRequest("tema", "sports"))), 1)
        provider._news.side_effect = WebError("timeout", stage="network", code="timeout")
        with self.assertRaisesRegex(WebError, "indisponiveis"):
            provider.search(ResearchRequest("tema", "sports"))

    def test_mwmbl_rejects_http_unrelated_and_private_destinations(self):
        rows = {"results": [
            {"title": "Assunto sem relacao", "url": "https://example.org/other", "content": "vazio"},
            {"title": "Python documentation", "url": "http://example.org/python", "content": "python"},
            {"title": "Python release notes", "url": "https://docs.python.org/3/",
             "content": "nova versao Python"},
            {"title": "Python privado", "url": "https://localhost/private", "content": "python"}]}
        provider = PublicResearchProvider(Mock(get=Mock(return_value=(json.dumps(rows).encode(),
                                                               "application/json"))))
        sources = provider._mwmbl("nova versao Python")
        self.assertEqual([s.url for s in sources], ["https://docs.python.org/3/"])

    def test_general_search_prioritizes_official_source_when_present(self):
        rows = {"results": [
            {"title": "NASA Artemis comentario", "url": "https://example.org/artemis",
             "content": "NASA Artemis"},
            {"title": "NASA Artemis programa", "url": "https://www.nasa.gov/artemis/",
             "content": "NASA Artemis"}]}
        provider = PublicResearchProvider(Mock(get=Mock(return_value=(json.dumps(rows).encode(),
                                                               "application/json"))))
        sources = provider._mwmbl("NASA Artemis")
        self.assertEqual([source.identifier for source in sources], ["S1", "S2"])
        self.assertEqual(sources[0].url, "https://www.nasa.gov/artemis/")

    def test_general_falls_back_to_wikipedia_when_index_empty(self):
        provider = PublicResearchProvider(Mock())
        provider._mwmbl = Mock(return_value=[])
        provider._general = Mock(return_value=[Source("S1", "Tema", "https://pt.wikipedia.org/",
                                                      "Resumo", "2026-01-01")])
        self.assertEqual(provider.search(ResearchRequest("tema", "general"))[0].title, "Tema")

    def test_news_query_removes_generic_modifiers(self):
        provider = PublicResearchProvider(Mock())
        provider._bing_news = Mock(return_value=[Source("S1", "Artemis", "https://nasa.gov/",
                                                       "Resumo", "2026-01-01")])
        provider.search(ResearchRequest("ultimas noticias recentes Artemis NASA", "news"))
        self.assertEqual(provider._bing_news.call_args.args[0], "Artemis NASA")

    def test_rss_entities_and_local_article_are_rejected(self):
        provider = PublicResearchProvider(Mock(get=Mock(return_value=(
            b'<!DOCTYPE rss [<!ENTITY x "bad">]><rss/>', "application/xml"))))
        with self.assertRaisesRegex(WebError, "entidade"):
            provider._bing_news("tema")
        feed = "<rss><channel>" + rss_item("Tema recente", "https://localhost/private",
                                            "Tema") + "</channel></rss>"
        provider.client.get.return_value = (feed.encode(), "application/xml")
        self.assertEqual(provider._bing_news("tema"), [])

    def test_planner_accepts_sports_without_local_skill_execution(self):
        skills = build_coordinator(audit=Mock(), settings=SkillSettings({}, {}, None))
        response = {"choices": [{"message": {"tool_calls": [{"function": {
            "name": "research_public_web", "arguments": json.dumps({
                "query": "ultimo jogo Corinthians", "topic": "sports"})}}]},
            "finish_reason": "tool_calls"}]}
        with patch("personal_ai.planner.json_request", return_value=response):
            plan = LMStudioToolPlanner("http://127.0.0.1:1234/v1").plan(PlanningInput(
                "Qual foi o ultimo jogo do Corinthians?", "qwen/qwen3.5-9b",
                skills.registry, frozenset(), None, True, None))
        self.assertEqual(plan.decision, "research")
        self.assertEqual(plan.research.topic, "sports")
        self.assertIsNone(skills.last_request)

    def test_club_news_is_not_treated_as_match_result(self):
        skills = build_coordinator(audit=Mock(), settings=SkillSettings({}, {}, None))
        response = {"choices": [{"message": {"tool_calls": [{"function": {
            "name": "research_public_web", "arguments": json.dumps({
                "query": "noticias Corinthians", "topic": "sports"})}}]},
            "finish_reason": "tool_calls"}]}
        with patch("personal_ai.planner.json_request", return_value=response):
            plan = LMStudioToolPlanner("http://127.0.0.1:1234/v1").plan(PlanningInput(
                "Quais as ultimas noticias do Corinthians?", "qwen/qwen3.5-9b",
                skills.registry, frozenset(), None, True, None))
        self.assertEqual(plan.research.topic, "news")

    def test_shared_conversation_research_has_no_local_action(self):
        skills = build_coordinator(audit=Mock(), settings=SkillSettings({}, {}, None))
        provider = Mock(name="provider", search=Mock(return_value=[Source(
            "S1", "Corinthians vence Gremio por 3 a 1", "https://example.org/match",
            "Partida em 29 de novembro de 2026", datetime.now(timezone.utc).isoformat())]))
        provider.name = "mock"
        hermes = Mock(ask=Mock(return_value="A fonte relata vitoria por 3 a 1 [S1]."))
        planner = Mock(plan=Mock(return_value=Plan("research", research=ResearchRequest(
            "ultimo jogo Corinthians", "sports"))))
        app = LuffyConversation(hermes, Mock(list=Mock(return_value=[])), identity="Luffy",
                                 skills=skills, planner=planner,
                                 web=WebResearch(provider, enabled=True))
        answer = app.ask("Qual foi o ultimo jogo do Corinthians?", "qwen/qwen3.5-9b",
                         session_id="sports-test")
        self.assertIn("https://example.org/match", answer)
        self.assertIn("não confirmam", answer)
        hermes.ask.assert_not_called()
        self.assertIsNone(skills.last_request)
