"""Validação opcional com Qwen local e consultas públicas; navegador sempre simulado."""
import json
import sys
import time
from unittest.mock import Mock, patch

from personal_ai.config import load_settings
from personal_ai.conversation import LuffyConversation
from personal_ai.planner import LMStudioToolPlanner
from personal_ai.skills.catalog import build_coordinator
from personal_ai.web import PublicResearchProvider, SafeWebClient, Source, WebResearch


QUESTIONS = [
    "E aí, Lufizinho, quanto que tal o Bitcoin hoje? Hoje, hoje, meu?",
    "Eu quero que você entre no Google agora e veja qual o preço que o bitcoin está sendo negociado agora.",
    "Não, eu quero que você me diga aqui no chat, qual que é o preço do bitcoin que está sendo cotado hoje.",
    "Vai chover amanhã em Jacareí?",
    "Qual a temperatura agora em Jacareí?",
]


def main():
    settings = load_settings()
    events = []
    trace = lambda event, details: events.append((event, details))
    coordinator = build_coordinator(audit=Mock())
    app = LuffyConversation(
        Mock(ask=Mock(side_effect=RuntimeError("Síntese local inesperada"))),
        Mock(list=Mock(return_value=[])), identity="Luffy", skills=coordinator,
        planner=LMStudioToolPlanner(settings.lmstudio_url, trace=trace),
        planner_model=settings.planner_model_id or settings.model_id,
        web=WebResearch(PublicResearchProvider(SafeWebClient(timeout=12), trace=trace),
                        enabled=True, trace=trace), trace=trace)
    with patch("personal_ai.skills.catalog.open_url", side_effect=AssertionError("browser")):
        selected = ((1, QUESTIONS[0]), (4, QUESTIONS[3])) if "--smoke" in sys.argv[1:] else tuple(
            enumerate(QUESTIONS, 1))
        for number, question in selected:
            events.clear()
            started = time.monotonic()
            try:
                answer = app.ask(question, settings.model_id, session_id="web-correction-test")
                error = ""
            except Exception as exc:
                answer, error = "", type(exc).__name__
            stages = {key: value for key, value in events
                      if key in {"planner", "web_provider", "web_validation", "web_synthesis",
                                 "web_fallback", "compound_request", "turn_time"}}
            print(json.dumps({"case": number, "answer": answer[:450], "error": error,
                              "stages": stages,
                              "measured_total_ms": round((time.monotonic() - started) * 1000)},
                             ensure_ascii=True), flush=True)

    # Reproduz uma falha real de contrato de referencias, sem inventar dados de mercado.
    failure_provider = Mock(name="failure-provider")
    failure_provider.name = "simulated-public-source"
    failure_provider.search.return_value = [Source(
        "S1", "Fonte de teste", "https://example.org/public", "Dado de teste", "2026-01-01")]
    failure_app = LuffyConversation(
        Mock(ask=Mock(return_value="Dado de teste sem referência")),
        Mock(list=Mock(return_value=[])), identity="Luffy",
        skills=build_coordinator(audit=Mock()),
        planner=LMStudioToolPlanner(settings.lmstudio_url, trace=trace),
        planner_model=settings.planner_model_id or settings.model_id,
        web=WebResearch(failure_provider, enabled=True, trace=trace), trace=trace)
    for number, question in ((6, QUESTIONS[2]),
                             (7, "E por que você não conseguiu identificar essa informação agora?")):
        events.clear()
        started = time.monotonic()
        answer = failure_app.ask(question, settings.model_id,
                                 session_id="web-correction-failure")
        stages = {key: value for key, value in events
                  if key in {"planner", "web_provider", "web_validation", "web_synthesis",
                             "web_fallback", "web_followup", "turn_time"}}
        print(json.dumps({"case": number, "answer": answer[:450], "stages": stages,
                          "measured_total_ms": round((time.monotonic() - started) * 1000)},
                         ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
