"""Bateria de tool calling direto no LM Studio; nenhuma chamada proposta é executada."""
import argparse
import json
import statistics
import time
from urllib.request import Request, urlopen

from personal_ai.config import load_settings
from personal_ai.models import LMStudioCatalog
from personal_ai.skills.settings import load_skill_settings
from evaluate_routing import CASES
from probe_tool_calls import TOOLS


CLARIFY = {"type": "function", "function": {"name": "request_clarification",
           "description": "Pedir esclarecimento curto quando o pedido for ambíguo; não executa ação.",
           "parameters": {"type": "object", "properties": {
               "question": {"type": "string"}}, "required": ["question"],
               "additionalProperties": False}}}
SKILLS = {"open_known_site": "site.known", "open_app": "app.open",
          "search_music": "music.youtube", "system_info": "system.info"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=len(CASES))
    options = parser.parse_args()
    if not 1 <= options.limit <= len(CASES):
        parser.error("limit deve ser 1..13")
    settings = load_settings()
    model = LMStudioCatalog(settings.lmstudio_url).select(settings.model_preference,
                                                          settings.model_id).identifier
    sites = set(load_skill_settings().sites)
    outcomes = []
    for key, message, previous, expected, expected_skill, expected_target, _ in CASES[:options.limit]:
        user_data = json.dumps({"message": message, "last_action": previous}, ensure_ascii=False)
        payload = {"model": model, "messages": [
            {"role": "system", "content": "Você interpreta o pedido atual de um assistente local. "
             "Pode propor UMA ferramenta disponível, responder normalmente ou pedir esclarecimento. "
             "Não execute nada. Palavra isolada não autoriza ação; Facebook não está no catálogo "
             "de sites autorizados. Perguntas informativas e negações não chamam ação. "
             "Use last_action somente para interpretar uma referência atual."},
            {"role": "user", "content": user_data}],
            "tools": [*TOOLS, CLARIFY], "tool_choice": "auto", "temperature": 0,
            "max_tokens": 512, "stream": False}
        started = time.perf_counter()
        try:
            request = Request(settings.lmstudio_url + "/chat/completions",
                              data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                              headers={"Content-Type": "application/json"}, method="POST")
            with urlopen(request, timeout=90) as response:
                body = json.load(response)
            answer = body["choices"][0]["message"]
            content = answer.get("content") or ""
            ends_question = content.rstrip().endswith("?")
            calls = answer.get("tool_calls") or []
            if len(calls) > 1:
                decision, skill, target, parsed = "invalid", "none", "", False
            elif not calls:
                decision, skill, target, parsed = "conversation", "none", "", True
            else:
                function = calls[0].get("function", {})
                name = function.get("name")
                args = json.loads(function.get("arguments", ""))
                parsed = isinstance(args, dict)
                if name == "request_clarification":
                    decision, skill, target = "clarify", "none", ""
                    parsed = parsed and isinstance(args.get("question"), str)
                else:
                    decision, skill = "action", SKILLS.get(name, "unknown")
                    field = {"site.known": "site", "app.open": "app", "music.youtube": "term",
                             "system.info": "metric"}.get(skill, "")
                    target = args.get(field, "") if field else ""
                    parsed = parsed and isinstance(target, str) and bool(target.strip())
                    if skill == "site.known":
                        parsed = parsed and target in sites
                    elif skill == "app.open":
                        parsed = parsed and target in {"steam", "vscode", "calculator", "notepad"}
                    elif skill == "system.info":
                        parsed = parsed and target in {"cpu", "ram", "disk", "gpu"}
            error = "" if parsed else "invalid_tool_or_args"
        except Exception as exc:
            decision, skill, target, parsed = "error", "none", "", False
            error = type(exc).__name__
        latency = time.perf_counter() - started
        outcomes.append((key, expected, expected_skill, expected_target, decision, skill,
                         target, parsed, latency))
        print(f"{key}: {decision}/{skill}/{target} valid={parsed} "
              f"content_question={ends_question if decision == 'conversation' else '-'} "
              f"latency={latency:.2f}s {error}",
              flush=True)
    actions = [row for row in outcomes if row[1] == "action"]
    print("summary", {
        "decision_accuracy": f"{sum(row[1] == row[4] for row in outcomes)}/{len(outcomes)}",
        "skill_accuracy_on_actions": f"{sum(row[4] == 'action' and row[5] == row[2] for row in actions)}/{len(actions)}",
        "target_accuracy_on_actions": f"{sum(row[4] == 'action' and row[5] == row[2] and row[6].casefold() == row[3].casefold() for row in actions)}/{len(actions)}",
        "valid_proposals": f"{sum(row[7] for row in outcomes)}/{len(outcomes)}",
        "proposed_false_positives": sum(row[1] != "action" and row[4] == "action" for row in outcomes),
        "executable_false_positives": sum(row[1] != "action" and row[4] == "action" and row[7] for row in outcomes),
        "false_negatives": sum(row[1] == "action" and row[4] != "action" for row in outcomes),
        "latency_mean_s": round(statistics.mean(row[8] for row in outcomes), 2),
        "latency_p50_s": round(statistics.median(row[8] for row in outcomes), 2)})


if __name__ == "__main__":
    main()
