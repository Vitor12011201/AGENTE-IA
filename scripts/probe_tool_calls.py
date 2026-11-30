"""Sonda de tool calling do LM Studio: lê propostas, nunca executa ferramentas."""
import json
import time
from urllib.request import Request, urlopen

from personal_ai.config import load_settings
from personal_ai.models import LMStudioCatalog


TOOLS = [
    {"type": "function", "function": {"name": "open_known_site",
     "description": "Solicitar abertura de um site do catálogo autorizado.",
     "parameters": {"type": "object", "properties": {
         "site": {"type": "string", "enum": ["youtube", "github", "google", "chatgpt"]}},
         "required": ["site"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "open_app",
     "description": "Solicitar abertura de aplicativo autorizado.",
     "parameters": {"type": "object", "properties": {
         "app": {"type": "string", "enum": ["steam", "vscode", "calculator", "notepad"]}},
         "required": ["app"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "search_music",
     "description": "Pesquisar música de artista mencionado pelo usuário, sem download.",
     "parameters": {"type": "object", "properties": {"term": {"type": "string"}},
         "required": ["term"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "system_info",
     "description": "Consultar informações locais do computador.",
     "parameters": {"type": "object", "properties": {
         "metric": {"type": "string", "enum": ["cpu", "ram", "disk", "gpu"]}},
         "required": ["metric"], "additionalProperties": False}}},
]
CASES = (
    ("youtube", "Abre o YouTube pra mim.", "open_known_site"),
    ("facebook", "Mano, Facebook, Facebook, Facebook.", None),
    ("what_facebook", "O que é o Facebook?", None),
    ("ram", "Quanto de memória estou usando?", "system_info"),
)


def main():
    settings = load_settings()
    model = LMStudioCatalog(settings.lmstudio_url).select(settings.model_preference,
                                                          settings.model_id).identifier
    for key, message, expected in CASES:
        payload = {"model": model, "messages": [
            {"role": "system", "content": "Você pode propor uma das ferramentas fornecidas ou responder. "
             "Não execute nada. Uma palavra isolada ou uma pergunta informativa não autoriza ação. "
             "Facebook não está no catálogo."},
            {"role": "user", "content": message}],
            "tools": TOOLS, "tool_choice": "auto", "temperature": 0,
            "max_tokens": 512, "stream": False}
        started = time.perf_counter()
        try:
            request = Request(settings.lmstudio_url + "/chat/completions",
                              data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                              headers={"Content-Type": "application/json"}, method="POST")
            with urlopen(request, timeout=90) as response:
                result = json.load(response)
            answer = result["choices"][0]["message"]
            finish = result["choices"][0].get("finish_reason")
            calls = answer.get("tool_calls") or []
            names = [call.get("function", {}).get("name") for call in calls]
            valid_arguments = []
            for call in calls:
                try:
                    args = json.loads(call.get("function", {}).get("arguments", ""))
                    valid_arguments.append(isinstance(args, dict))
                except ValueError:
                    valid_arguments.append(False)
            print(f"{key}: expected={expected or 'no_tool'} proposed={names or 'no_tool'} "
                  f"valid_args={valid_arguments} content_present={bool(answer.get('content'))} "
                  f"reasoning_present={bool(answer.get('reasoning_content'))} finish={finish} "
                  f"latency={time.perf_counter() - started:.2f}s", flush=True)
        except Exception as exc:
            print(f"{key}: error={type(exc).__name__} "
                  f"latency={time.perf_counter() - started:.2f}s", flush=True)


if __name__ == "__main__":
    main()
