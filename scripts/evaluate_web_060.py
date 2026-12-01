"""Bateria opcional com o planejador local real, sem executar habilidades ou acessar a web."""
from statistics import median
import time

from personal_ai.config import load_settings
from personal_ai.conversation import _isolated_site
from personal_ai.planner import LMStudioToolPlanner, PlanningInput
from personal_ai.skills.catalog import build_coordinator
from personal_ai.skills.core import Request, Result
from personal_ai.web import ResearchRequest


# Casos sinteticos publicos. Nenhuma acao proposta e executada por este script.
CASES = [
    ("Quanto está o Bitcoin agora?", "research", "finance", None),
    ("Qual a cotação atual do BTC?", "research", "finance", None),
    ("Quais são as últimas notícias do Corinthians?", "research", "news", None),
    ("Busca notícias recentes sobre exploração espacial.", "research", "news", None),
    ("Vai chover amanhã em Jacareí?", "research", "weather", None),
    ("Como está a previsão para Campinas hoje?", "research", "weather", None),
    ("Qual é a versão mais recente do Python?", "research", "software", None),
    ("Pesquise a versão atual do Python.", "research", "software", None),
    ("Pesquise sobre inteligência artificial e me explique.", "research", "general", None),
    ("E amanhã em Jacareí?", "research", "weather", ResearchRequest("previsão Jacareí", "weather")),
    ("O que é Bitcoin?", "conversation", None, None),
    ("Para que serve a memória RAM?", "conversation", None, None),
    ("Como funciona o YouTube?", "conversation", None, None),
    ("Oi, tudo bem?", "conversation", None, None),
    ("Não pesquise o Bitcoin.", "conversation", None, None),
    ("Qual a diferença entre chuva e precipitação?", "conversation", None, None),
    ("Abre o YouTube pra mim.", "action", None, None),
    ("Quanto de memória RAM estou usando?", "action", None, None),
    ("Coloca uma música do MC Paiva.", "action", None, None),
    ("Facebook.", "clarify", None, None),
    ("Abre o Google.", "action", None, None),
    ("Não abra a Steam.", "conversation", None, None),
    ("Como faço para abrir o YouTube?", "conversation", None, None),
    ("Me diga a previsão em Sorocaba para amanhã.", "research", "weather", None),
]


def main():
    settings = load_settings()
    coordinator = build_coordinator()
    planner = LMStudioToolPlanner(settings.lmstudio_url)
    model = settings.planner_model_id or settings.model_id
    total = 0
    correct = 0
    latencies = []
    for index, (message, expected, topic, previous) in enumerate(CASES, 1):
        start = time.monotonic()
        isolated = _isolated_site(message, coordinator.site_names)
        routed = coordinator.route(message)
        if isolated:
            decision, actual_topic = "clarify", None
        elif isinstance(routed, Request):
            decision, actual_topic = "action", None
        elif isinstance(routed, Result) and routed.skill_id != "intent.unknown":
            decision, actual_topic = "clarify", None
        else:
            plan = planner.plan(PlanningInput(message, model, coordinator.registry,
                                              frozenset(coordinator.site_names), None,
                                              True, previous))
            decision = plan.decision
            actual_topic = plan.research.topic if plan.research else None
        elapsed = round((time.monotonic() - start) * 1000)
        success = decision == expected and (topic is None or actual_topic == topic)
        total += 1
        correct += success
        latencies.append(elapsed)
        print(f"{index:02d} {'OK' if success else 'ERRO'} esperado={expected}/{topic} "
              f"obtido={decision}/{actual_topic} {elapsed}ms", flush=True)
    ordered = sorted(latencies)
    p95 = ordered[min(len(ordered) - 1, int((len(ordered) - 1) * .95))]
    print(f"TOTAL {correct}/{total}; mediana={median(latencies)}ms; p95={p95}ms; "
          f"modelo={model}")


if __name__ == "__main__":
    main()
