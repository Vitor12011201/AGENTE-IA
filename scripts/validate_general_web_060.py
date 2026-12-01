"""Sonda publica opcional: fontes reais e resposta local, sem efeitos de habilidades."""
import json
import sys
import time
import uuid
from unittest.mock import Mock, patch

from personal_ai.cli import _no_tools
from personal_ai.config import load_settings
from personal_ai.conversation import LuffyConversation
from personal_ai.hermes import HermesClient, read_profile_key
from personal_ai.launcher import run_with_gateway
from personal_ai.planner import LMStudioToolPlanner
from personal_ai.skills.catalog import build_coordinator
from personal_ai.web import LMStudioWebSynthesizer, PublicResearchProvider, SafeWebClient, WebResearch


QUESTIONS = (
    "Qual foi o último jogo do Corinthians?",
    "Quais são as últimas notícias do Corinthians?",
    "Pesquise novidades do projeto Python e explique brevemente.",
    "Quais são as últimas notícias do Bitcoin?",
    "Pesquisa na internet o que é LEM Estúdio.",
    "Vai chover amanhã em Jacareí?",
    "Pesquise na web o que é Raycast.",
)


def main():
    settings = load_settings()
    print(json.dumps({"conversation_model": settings.model_id,
                      "planner_model": settings.planner_model_id}, ensure_ascii=True), flush=True)

    def run():
        client = HermesClient(settings.hermes_url, read_profile_key(settings.profile_home),
                              provider="lmstudio")
        _no_tools(settings, client)
        events = []
        trace = lambda event, details: events.append((event, details))
        skills = build_coordinator(audit=Mock())
        app = LuffyConversation(
            client, Mock(list=Mock(return_value=[])), identity="Luffy", skills=skills,
            planner=LMStudioToolPlanner(settings.lmstudio_url, trace=trace),
            planner_model=settings.planner_model_id or settings.model_id,
            web=WebResearch(PublicResearchProvider(SafeWebClient(timeout=8), trace=trace),
                            enabled=True, trace=trace), trace=trace,
            web_synthesizer=LMStudioWebSynthesizer(settings.lmstudio_url))
        with patch("personal_ai.skills.catalog.open_url",
                   side_effect=AssertionError("browser forbidden in validation")):
            options = {"--sports-only": (QUESTIONS[0],),
                       "--news-only": (QUESTIONS[1],),
                       "--bitcoin-news-only": (QUESTIONS[3],),
                       "--transcription-only": (QUESTIONS[4],),
                       "--weather-only": (QUESTIONS[5],),
                       "--raycast-only": (QUESTIONS[6],)}
            selected = next((questions for flag, questions in options.items()
                             if flag in sys.argv[1:]), QUESTIONS)
            for question in selected:
                events.clear()
                started = time.monotonic()
                session = "web-general-validation-" + uuid.uuid4().hex
                try:
                    answer = app.ask(question, settings.model_id,
                                     session_id=session)
                    error = ""
                except Exception as exc:
                    answer, error = "", type(exc).__name__
                useful = [{"event": event, **details} for event, details in events if event in {
                    "planner", "web_provider_attempt", "web_search", "web_synthesis",
                    "web_fallback", "turn_time"}]
                print(json.dumps({"question": question, "answer": answer[:1000],
                                  "error": error, "events": useful,
                                  "elapsed_ms": int((time.monotonic() - started) * 1000)},
                                 ensure_ascii=True), flush=True)
                if question == QUESTIONS[4] and "Você quis dizer" in answer:
                    events.clear()
                    started = time.monotonic()
                    followup = app.ask("sim", settings.model_id, session_id=session)
                    print(json.dumps({"question": "sim", "answer": followup[:1000],
                                      "events": [{"event": e, **d} for e, d in events if e in {
                                          "web_provider_attempt", "web_search", "web_synthesis",
                                          "web_fallback", "turn_time"}],
                                      "elapsed_ms": int((time.monotonic() - started) * 1000)},
                                     ensure_ascii=True), flush=True)

    return run_with_gateway(settings, run)


if __name__ == "__main__":
    main()
