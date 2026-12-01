"""Avaliacao reservada do planejador local; nao acessa web nem executa habilidades."""
import json
import statistics
import time
from unittest.mock import Mock

from personal_ai.config import load_settings
from personal_ai.planner import LMStudioToolPlanner, PlanningInput
from personal_ai.skills.catalog import build_coordinator


CASES = (
    ("Há notícia recente sobre a missão Europa Clipper?", "news"),
    ("Qual foi o placar mais recente do Flamengo?", "sports"),
    ("Será que chove amanhã em Campinas?", "weather"),
    ("Qual a cotação do BTC em dólares neste instante?", "finance"),
    ("Pesquise na web o que é Raycast.", "general"),
    ("Saiu alguma notícia nova sobre o Firefox?", "news"),
    ("Quanto custa um bitcoin neste minuto?", "finance"),
    ("O que é DNS?", "conversation"),
    ("Não pesquise sobre a NASA.", "conversation"),
    ("Tem notícias do dólar hoje?", "news"),
    ("Qual foi a última partida do Palmeiras?", "sports"),
    ("Para que serve um navegador?", "conversation"),
)


def main():
    settings = load_settings()
    registry = build_coordinator(audit=Mock()).registry
    planner = LMStudioToolPlanner(settings.lmstudio_url)
    durations = []
    hits = 0
    for index, (message, expected) in enumerate(CASES, 1):
        started = time.monotonic()
        plan = planner.plan(PlanningInput(message, settings.planner_model_id or settings.model_id,
                                          registry, frozenset(), None, True, None))
        elapsed = int((time.monotonic() - started) * 1000)
        durations.append(elapsed)
        actual = plan.research.topic if plan.decision == "research" and plan.research else plan.decision
        hits += actual == expected
        print(json.dumps({"case": index, "expected": expected, "actual": actual,
                          "latency_ms": elapsed}, ensure_ascii=False), flush=True)
    ordered = sorted(durations)
    print(json.dumps({"model": settings.planner_model_id or settings.model_id,
                      "correct": hits, "total": len(CASES),
                      "median_ms": statistics.median(durations),
                      "p95_ms": ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]},
                     ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
