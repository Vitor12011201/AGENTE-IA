"""Sonda opcional publica: quatro perguntas reais, sem efeitos de habilidades locais."""
import json
import sys
import time
import uuid
from unittest.mock import Mock

from personal_ai.cli import _no_tools
from personal_ai.config import load_settings
from personal_ai.conversation import LuffyConversation
from personal_ai.hermes import HermesClient, read_profile_key
from personal_ai.launcher import run_with_gateway
from personal_ai.planner import LMStudioToolPlanner
from personal_ai.skills.catalog import build_coordinator
from personal_ai.web import PublicResearchProvider, SafeWebClient, WebResearch


def _run(settings):
    client = HermesClient(settings.hermes_url, read_profile_key(settings.profile_home),
                          provider="lmstudio")
    _no_tools(settings, client)
    coordinator = build_coordinator(audit=Mock())
    web = WebResearch(PublicResearchProvider(SafeWebClient(timeout=12)), enabled=True)
    app = LuffyConversation(client, Mock(list=Mock(return_value=[])),
                            skills=coordinator,
                            planner=LMStudioToolPlanner(settings.lmstudio_url),
                            planner_model=settings.planner_model_id or settings.model_id,
                            web=web,
                            trace=lambda event, details: print(json.dumps(
                                {"event": event, **details}, ensure_ascii=True), flush=True)
                            if event in {"web_search", "web_fallback", "web_synthesis"} else None)
    session = "web-validation-" + uuid.uuid4().hex
    questions = ["Quanto está o Bitcoin agora?",
                 "Quais as últimas notícias do Corinthians?",
                 "Qual é a versão mais recente do Python?",
                 "Vai chover amanhã em Jacareí?"]
    if "--weather-only" in sys.argv[1:]:
        questions = questions[-1:]
    elif "--finance-only" in sys.argv[1:]:
        questions = questions[:1]
    elif "--exact-failure" in sys.argv[1:]:
        questions = ["Não, eu quero que você me diga aqui no chat, qual que é o preço do bitcoin que está sendo cotado hoje."]
    for question in questions:
        start = time.monotonic()
        answer = app.ask(question, settings.model_id, session_id=session)
        print(json.dumps({"question": question, "answer": answer[:1000],
                          "elapsed_ms": round((time.monotonic() - start) * 1000)},
                         ensure_ascii=True), flush=True)


def main():
    settings = load_settings()
    return run_with_gateway(settings, lambda: _run(settings))


if __name__ == "__main__":
    main()
