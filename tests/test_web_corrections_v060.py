"""Regressoes das observacoes manuais, sem navegador, microfone ou internet."""
from datetime import datetime, timezone
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from personal_ai.conversation import LuffyConversation
from personal_ai.http import LocalAPIError
from personal_ai.planner import LMStudioToolPlanner, Plan, PlanningInput
from personal_ai.skills.catalog import build_coordinator
from personal_ai.skills.core import Request, Result, Status
from personal_ai.skills.settings import SkillSettings
from personal_ai.skills.intent import has_second_goal
from personal_ai.web import (PublicResearchProvider, ResearchRequest, Source, StructuredFact,
                             WebError, WebResearch, grounded_answer, safe_public_query,
                             validate_sources)


FIRST = "E aí, Lufizinho, quanto que tal o Bitcoin hoje? Hoje, hoje, meu?"
SECOND = ("Eu quero que você entre no Google agora e veja qual o preço que o bitcoin "
          "está sendo negociado agora.")
THIRD = ("Não, eu quero que você me diga aqui no chat, qual que é o preço do bitcoin "
         "que está sendo cotado hoje.")
FOURTH = "E por que você não conseguiu identificar essa informação agora?"


def quote_source():
    stamp = datetime.now(timezone.utc).isoformat()
    return Source("S1", "Coinbase Exchange BTC-USD",
                  "https://api.exchange.coinbase.com/products/BTC-USD/ticker",
                  "Preço de último negócio: 123.45 USD por BTC", stamp,
                  event_at=stamp, fact=StructuredFact("bitcoin_quote",
                                                    {"price_usd": "123.45", "traded_at": stamp}))


class ManualRegressionTests(TestCase):
    def setUp(self):
        self.events = []
        self.trace = lambda event, details: self.events.append((event, details))
        self.skills = build_coordinator(audit=Mock(), settings=SkillSettings(
            {"google": "https://www.google.com/"}, {}, None))
        self.provider = Mock(name="mock-provider")
        self.provider.name = "mock-provider"
        self.provider.search.return_value = [quote_source()]
        self.web = WebResearch(self.provider, enabled=True, trace=self.trace)
        self.hermes = Mock(ask=Mock(return_value="Síntese [S1]."))
        self.planner = Mock(plan=Mock(return_value=Plan(
            "research", research=ResearchRequest("Bitcoin", "finance", "today"))))
        self.app = LuffyConversation(self.hermes, Mock(list=Mock(return_value=[])),
                                     identity="Luffy", skills=self.skills, planner=self.planner,
                                     web=self.web, trace=self.trace)

    def test_first_transcript_is_public_research_not_private_data(self):
        self.assertTrue(safe_public_query(FIRST))
        self.assertFalse(safe_public_query("qual meu saldo agora"))
        answer = self.app.ask(FIRST, "qwen", session_id="s")
        self.assertIn("US$ 123,45", answer)
        self.assertIn("Coinbase", answer)
        self.hermes.ask.assert_not_called()

    def test_compound_site_request_is_not_reduced_to_browser_open(self):
        with patch("personal_ai.skills.catalog.open_url") as browser:
            answer = self.app.ask(SECOND, "qwen", session_id="s")
        browser.assert_not_called()
        self.assertIn("US$ 123,45", answer)
        self.assertTrue(any(event == "compound_request" for event, _ in self.events))

    def test_compound_site_proposal_cannot_silently_open_only_the_site(self):
        self.planner.plan.return_value = Plan("action", Request("site.known", {"site": "google"}))
        with patch("personal_ai.skills.catalog.open_url") as browser:
            answer = self.app.ask(SECOND, "qwen", session_id="s")
        browser.assert_not_called()
        self.assertIn("pesquise", answer)

    def test_simple_open_google_remains_fast_and_authorized(self):
        with patch("personal_ai.skills.catalog.open_url", return_value=Result(
                Status.SUCCESS, "site.known", "Abertura solicitada.")) as browser:
            answer = self.app.ask("Abre o Google", "qwen", session_id="s")
        self.assertEqual(answer, "Abertura solicitada.")
        browser.assert_called_once()
        self.planner.plan.assert_not_called()
        self.provider.search.assert_not_called()

    def test_compound_variations_are_reviewed_without_affecting_simple_open(self):
        routed = Request("site.known", {"site": "google"})
        for message in ("Abre o Google e me diga o resultado da busca.",
                        "Entra no Google e vê o valor mais recente.",
                        "Por favor, abre Google agora e depois me conta o que encontrou."):
            with self.subTest(message=message):
                self.assertTrue(has_second_goal(message, routed))
        self.assertFalse(has_second_goal("Abre o Google agora.", routed))

    def test_third_transcript_answers_without_second_inference(self):
        answer = self.app.ask(THIRD, "qwen", session_id="s")
        self.assertIn("US$ 123,45", answer)
        self.hermes.ask.assert_not_called()
        self.assertTrue(any(event == "web_synthesis" and details["mode"] == "deterministic"
                            for event, details in self.events))

    def test_fourth_transcript_explains_actual_previous_failure(self):
        self.provider.search.side_effect = WebError("HTTP 429", stage="provider", code="http_429")
        self.app.ask(THIRD, "qwen", session_id="s")
        self.planner.plan.reset_mock()
        self.provider.search.reset_mock()
        explanation = self.app.ask(FOURTH, "qwen", session_id="s")
        self.assertIn("HTTP 429", explanation)
        self.planner.plan.assert_not_called()
        self.provider.search.assert_not_called()
        self.assertNotIn("HTTP 429", self.app.ask(FOURTH, "qwen", session_id="outra"))

    def test_reference_failure_has_specific_reason_and_followup(self):
        self.provider.search.return_value = [Source("S1", "Fonte", "https://example.org/x",
                                                   "Dado público", "2026-01-01")]
        self.hermes.ask.return_value = "Dado público sem marcador"
        self.assertIn("Não consegui verificar", self.app.ask(THIRD, "qwen", session_id="s"))
        self.assertTrue(any(event == "web_fallback" and details["stage"] == "references"
                            and details["code"] == "missing_citation"
                            for event, details in self.events))
        self.assertIn("sem citar", self.app.ask(FOURTH, "qwen", session_id="s"))

    def test_model_failure_keeps_validated_structured_fact(self):
        self.hermes.ask.side_effect = LocalAPIError("modelo indisponível")
        answer = self.app.ask("Explique a cotação do Bitcoin hoje", "qwen", session_id="s")
        self.assertIn("US$ 123,45", answer)
        self.assertIn("não consegui concluir", answer)
        self.assertIn("https://api.exchange.coinbase.com", answer)

    def test_no_invented_quote_when_structured_data_invalid(self):
        self.provider.search.side_effect = WebError("inválida", stage="validation",
                                                    code="invalid_quote")
        answer = self.app.ask(THIRD, "qwen", session_id="s")
        self.assertIn("Não consegui verificar", answer)
        self.hermes.ask.assert_not_called()
        self.assertIn("incompleta", self.app.ask(FOURTH, "qwen", session_id="s"))

    def test_metrics_separate_provider_validation_synthesis_and_total(self):
        self.app.ask(THIRD, "qwen", session_id="s")
        kinds = {event for event, _ in self.events}
        self.assertTrue({"web_provider", "web_validation", "web_synthesis", "turn_time"} <= kinds)


class StructuredProviderTests(TestCase):
    def test_invalid_and_stale_quotes_fail_validation(self):
        bad = [
            {"price": "NaN", "time": datetime.now(timezone.utc).isoformat()},
            {"price": "100", "time": "invalid"},
            {"price": "100", "time": "2020-01-01T00:00:00Z"},
        ]
        for row in bad:
            with self.subTest(row=row):
                client = Mock(get=Mock(return_value=(json.dumps(row).encode(),
                                                    "application/json")))
                with self.assertRaises(WebError):
                    PublicResearchProvider(client).search(ResearchRequest("Bitcoin", "finance"))

    def test_reference_failures_have_distinct_codes(self):
        source = Source("S1", "Fonte", "https://example.org/", "dado", "2026-01-01")
        cases = [("sem referência", "missing_citation"),
                 ("dado [S9]", "unknown_citation"),
                 ("dado [S1] https://inventado.example/", "unverified_url")]
        for answer, code in cases:
            with self.subTest(code=code), self.assertRaises(WebError) as raised:
                grounded_answer(answer, [source])
            self.assertEqual(raised.exception.code, code)

    def test_substituted_provider_cannot_supply_unvalidated_fact(self):
        source = quote_source()
        corrupted = Source(source.identifier, source.title, source.url, source.excerpt,
                           source.retrieved_at, fact=StructuredFact(
                               "bitcoin_quote", {"price_usd": "NaN", "traded_at": source.event_at}))
        with self.assertRaises(WebError) as raised:
            validate_sources([corrupted])
        self.assertEqual(raised.exception.code, "invalid_structured_fact")

    def test_weather_current_temperature_is_validated_and_rendered_without_llm(self):
        geo = {"results": [{"name": "Jacareí", "country": "Brasil",
                            "latitude": -23.3, "longitude": -45.9}]}
        forecast = {"daily": {"time": ["2026-12-01"],
                              "temperature_2m_min": [19], "temperature_2m_max": [30],
                              "precipitation_probability_max": [40]},
                    "current": {"temperature_2m": 27.5, "time": "2026-12-01T15:15"}}
        client = Mock(get=Mock(side_effect=[(json.dumps(geo).encode(), "application/json"),
                                           (json.dumps(forecast).encode(), "application/json")]))
        sources = PublicResearchProvider(client).search(
            ResearchRequest("temperatura em Jacareí", "weather", "now"))
        self.assertEqual(sources[0].fact.kind, "weather_now")
        validate_sources(sources)
