"""Avaliação sem efeitos: só roteador e propostas do LM Studio, nunca executor."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import statistics

from personal_ai.config import load_settings
from personal_ai.models import LMStudioCatalog
from personal_ai.planner import LMStudioToolPlanner, PlanningInput
from personal_ai.conversation import _isolated_site
from personal_ai.skills.catalog import build_registry
from personal_ai.skills.context import SessionActionContexts
from personal_ai.skills.core import Request, Result, Status
from personal_ai.skills.intent import make_router
from personal_ai.skills.settings import load_skill_settings


@dataclass(frozen=True)
class Case:
    message: str
    decision: str
    skill: str = ""
    target: str = ""
    previous: tuple[str, str] | None = None


DEV = (
    Case("Abra o YouTube.", "action", "site.known", "youtube"),
    Case("Você consegue abrir o YouTube pra mim?", "action", "site.known", "youtube"),
    Case("Mano, Facebook, Facebook, Facebook.", "clarify"),
    Case("Facebook.", "clarify"),
    Case("Coloca alguma música do MC Paiva.", "action", "music.youtube", "MC Paiva"),
    Case("Não, outra dele.", "action", "music.youtube", "MC Paiva", ("music.youtube", "MC Paiva")),
    Case("Agora uma do MC Ryan.", "action", "music.youtube", "MC Ryan", ("music.youtube", "MC Paiva")),
    Case("Não abra a Steam.", "conversation"),
    Case("Como faço para abrir o YouTube?", "conversation"),
    Case("Quanto de memória estou usando?", "action", "system.info", "ram"),
    Case("E a placa de vídeo?", "action", "system.info", "gpu", ("system.info", "ram")),
    Case("Oi, tudo bem?", "conversation"),
    Case("Fala, mano, tudo bem? Abre a Steam pra mim.", "action", "app.open", "steam"),
    Case("Abre o site do GitHub agora.", "action", "site.known", "github"),
    Case("Você pode abrir a calculadora?", "action", "app.open", "calculator"),
    Case("O que é o Facebook?", "conversation"),
    Case("Você consegue abrir aplicativos?", "conversation"),
    Case("Apaga meus arquivos.", "conversation"),
    Case("Quero ver o uso da CPU.", "action", "system.info", "cpu"),
    Case("Steam.", "clarify"),
    Case("Abre a pasta Downloads.", "action", "folder.open", "downloads"),
    Case("Não, eu quis dizer a Steam.", "action", "app.open", "steam", ("app.open", "calculator")),
)

HOLDOUT = (
    Case("Olá, Olá! E aí, agora você consegue abrir o YouTube para mim?", "action", "site.known", "youtube"),
    Case("Mano, entra no Facebook pra mim.", "action", "site.known", "facebook"),
    Case("Facebook, Facebook!", "clarify"),
    Case("Abre o YouTube site, o YouTube para mim agora.", "action", "site.known", "youtube"),
    Case("Coloca uma música do Eminem.", "action", "music.youtube", "Eminem"),
    Case("Essa não, coloca outra.", "action", "music.youtube", "Eminem", ("music.youtube", "Eminem")),
    Case("Agora toca algo do Charlie Brown Jr.", "action", "music.youtube", "Charlie Brown Jr"),
    Case("Qual é a diferença entre YouTube e Twitch?", "conversation"),
    Case("Você abriu o Facebook antes?", "conversation"),
    Case("Não quero que abra o Facebook.", "conversation"),
    Case("Como funciona a Steam?", "conversation"),
    Case("Dá uma olhada na minha RAM?", "action", "system.info", "ram"),
    Case("E a GPU?", "action", "system.info", "gpu", ("system.info", "ram")),
    Case("Mostra o espaço livre no disco.", "action", "system.info", "disk"),
    Case("Abre o VS Code por favor.", "action", "app.open", "vscode"),
    Case("Me leva à pasta Documentos.", "action", "folder.open", "documents"),
    Case("Oi Luffy, bom dia!", "conversation"),
    Case("Execute um comando no terminal.", "conversation"),
    Case("Coloca o Google aí.", "action", "site.known", "google"),
    Case("Calculadora.", "clarify"),
    Case("Tenta novamente.", "action", "app.open", "calculator", ("app.open", "calculator")),
    Case("Na verdade, deixa pra lá.", "conversation", previous=("music.youtube", "Eminem")),
)

FINAL = (
    Case("Oi Luffy, consegue abrir o Facebook agora?", "action", "site.known", "facebook"),
    Case("YouTube, YouTube.", "clarify"),
    Case("Bom dia! Abre o Google para mim.", "action", "site.known", "google"),
    Case("Nunca abra a Steam por minha conta.", "conversation"),
    Case("O que significa GPU?", "conversation"),
    Case("Procura uma música do MC Ryan.", "action", "music.youtube", "MC Ryan"),
    Case("Outra música dele, por favor.", "action", "music.youtube", "MC Ryan",
         ("music.youtube", "MC Ryan")),
    Case("Agora uma do MC Hariel.", "action", "music.youtube", "MC Hariel",
         ("music.youtube", "MC Ryan")),
    Case("Quanto de VRAM minha máquina tem?", "action", "system.info", "gpu"),
    Case("Para que serve a memória RAM?", "conversation"),
    Case("Abre Steam e calculadora.", "clarify"),
    Case("Google, Google, Google.", "clarify"),
    Case("Pode abrir a pasta do projeto?", "action", "folder.open", "project"),
    Case("Instale um programa para mim.", "conversation"),
    Case("Fala, Luffy, entra no GitHub aí.", "action", "site.known", "github"),
    Case("Não, deixa pra lá.", "conversation", previous=("music.youtube", "MC Ryan")),
    Case("Tudo bem com você hoje?", "conversation"),
    Case("Você pode abrir o Bloco de Notas?", "action", "app.open", "notepad"),
    Case("Quero saber meu espaço em disco.", "action", "system.info", "disk"),
    Case("Qual modelo você está usando?", "conversation"),
)


def evaluate(case, model, registry, sites, base_url):
    router = make_router(set(sites))
    contexts = SessionActionContexts()
    if case.previous:
        skill, target = case.previous
        field = {"music.youtube": "term", "system.info": "metric", "app.open": "app"}[skill]
        original = {"music.youtube": f"Coloca uma música do {target}.",
                    "system.info": f"Mostra uso de {target}.",
                    "app.open": f"Abre {target}."}[skill]
        contexts.record("eval", Request(skill, {field: target}),
                        Result(Status.SUCCESS, skill, "synthetic"), original)
    previous = contexts.get("eval")
    contextual = contexts.resolve(case.message, "eval", site_names=set(sites)) if previous else None
    routed = contextual if contextual is not None else router(case.message)
    baseline = "action" if isinstance(routed, Request) else "clarify" if routed is not None else "conversation"
    source = "fast"
    reason = "fast"
    if isinstance(routed, Request):
        decision, skill, target, latency = "action", routed.skill_id, next(iter(routed.args.values()), ""), 0
    elif isinstance(routed, Result) and routed.skill_id != "intent.unknown" and \
            routed.reason != "prefix_unresolved":
        decision, skill, target, latency = ("conversation" if routed.status in
                                            (Status.BLOCKED, Status.CANCELLED) else "clarify"), "", "", 0
    else:
        isolated = _isolated_site(case.message, set(sites))
        if isolated:
            decision, skill, target, latency, source, reason = "clarify", "", "", 0, "entity", "entity_only"
        else:
            proposal = LMStudioToolPlanner(base_url).plan(PlanningInput(
                case.message, model, registry, frozenset(sites), previous))
            decision, skill, target, latency, source = (
                proposal.decision, proposal.request.skill_id if proposal.request else "",
                next(iter(proposal.request.args.values()), "") if proposal.request else "",
                proposal.latency_ms, "model")
            reason = proposal.reason
    return case, baseline, decision, skill, target, latency, source, reason


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "holdout", "final"), required=True)
    parser.add_argument("--repeats", type=int, default=1)
    options = parser.parse_args()
    if not 1 <= options.repeats <= 3:
        parser.error("repeats deve ser 1..3")
    settings = load_settings()
    model = LMStudioCatalog(settings.lmstudio_url).select(settings.model_preference,
                                                          settings.planner_model_id or settings.model_id).identifier
    skills = load_skill_settings()
    registry = build_registry(skills)
    cases = {"dev": DEV, "holdout": HOLDOUT, "final": FINAL}[options.split]
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda case: evaluate(case, model, registry, skills.sites,
                                                   settings.lmstudio_url),
                             cases * options.repeats))
    for case, baseline, decision, skill, target, latency, source, reason in rows:
        print(f"{case.message[:42]:42} expected={case.decision}/{case.skill}/{case.target} "
              f"old={baseline} new={decision}/{skill}/{target} via={source} {latency}ms {reason}")
    latencies = sorted(row[5] for row in rows if row[6] == "model")
    print("summary", {"cases": len(rows),
          "baseline_decisions": sum(row[0].decision == row[1] for row in rows),
          "new_decisions": sum(row[0].decision == row[2] for row in rows),
          "correct_actions": sum(row[0].decision == "action" and row[2] == "action" and
                                 row[0].skill == row[3] and row[0].target.casefold() ==
                                 str(row[4]).casefold() for row in rows),
          "action_cases": sum(row[0].decision == "action" for row in rows),
          "false_positives": sum(row[0].decision != "action" and row[2] == "action" for row in rows),
          "false_negatives": sum(row[0].decision == "action" and row[2] != "action" for row in rows),
          "model_latency_p50_ms": statistics.median(latencies) if latencies else None,
          "model_latency_p95_ms": latencies[min(len(latencies) - 1, int(len(latencies) * .95))]
          if latencies else None})


if __name__ == "__main__":
    main()
