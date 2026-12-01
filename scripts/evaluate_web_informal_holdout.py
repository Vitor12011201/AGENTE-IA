"""20 frases inéditas de pesquisa; usa apenas Qwen local e não executa efeitos."""
from statistics import median

from personal_ai.config import load_settings
from personal_ai.planner import LMStudioToolPlanner, PlanningInput
from personal_ai.skills.catalog import build_coordinator
from personal_ai.skills.core import Request


CASES = [
    ("Luffy, me atualiza aí: qual valor de um BTC nesse momento?", "finance"),
    ("Cara, vê pra mim quanto tão cobrando por um bitcoin hoje.", "finance"),
    ("E aí, sabe a cotação do Bitcoin em dólar neste instante?", "finance"),
    ("Me fala o valor recente do BTC na Coinbase.", "finance"),
    ("Ô mano, quanto custa bitcoin agora, mais ou menos?", "finance"),
    ("Será que preciso de guarda-chuva amanhã em São José dos Campos?", "weather"),
    ("Me diz a previsão do tempo pra sábado em Taubaté?", "weather"),
    ("Tá fazendo quantos graus em Campinas neste momento?", "weather"),
    ("E aí, vai dar chuva hoje em Santos?", "weather"),
    ("Lufizinho, qual máxima prevista pra amanhã em Sorocaba?", "weather"),
    ("Tem release mais novo do Python no site oficial?", "software"),
    ("Me conta qual Python tá disponível pra baixar hoje.", "software"),
    ("Saiu qual versão atual do Python?", "software"),
    ("Qual release recente do Python?", "software"),
    ("Me atualiza das manchetes do Corinthians, por favor.", "news"),
    ("O que saiu de novo sobre exploração lunar?", "news"),
    ("Tá rolando notícia recente sobre energia solar?", "news"),
    ("Dá uma pesquisada pública sobre a história do rádio.", "general"),
    ("Procura fontes públicas sobre teoria musical e resume.", "general"),
    ("Consulta a Wikipédia e me explica fotossíntese.", "general"),
]


def main():
    settings = load_settings()
    coordinator = build_coordinator()
    planner = LMStudioToolPlanner(settings.lmstudio_url)
    model = settings.planner_model_id or settings.model_id
    correct = 0
    latencies = []
    for index, (message, expected_topic) in enumerate(CASES, 1):
        routed = coordinator.route(message)
        if isinstance(routed, Request):
            decision, topic, latency = "action", None, 0
        else:
            plan = planner.plan(PlanningInput(message, model, coordinator.registry,
                                              frozenset(coordinator.site_names), None, True))
            decision = plan.decision
            topic = plan.research.topic if plan.research else None
            latency = plan.latency_ms
        success = decision == "research" and topic == expected_topic
        correct += success
        latencies.append(latency)
        print(f"{index:02d} {'OK' if success else 'ERRO'} esperado=research/{expected_topic} "
              f"obtido={decision}/{topic} {latency}ms", flush=True)
    ordered = sorted(latencies)
    p95 = ordered[min(len(ordered) - 1, int((len(ordered) - 1) * .95))]
    print(f"TOTAL {correct}/{len(CASES)}; mediana={median(latencies)}ms; "
          f"p95={p95}ms; modelo={model}")


if __name__ == "__main__":
    main()
