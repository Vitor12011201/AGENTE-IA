"""Descoberta de modelos: id da API e janela ativa da CLI do LM Studio."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from .http import LocalAPIError, json_request
from .config import ROOT


@dataclass(frozen=True)
class LocalModel:
    identifier: str
    context_length: int | None


class LMStudioCatalog:
    def __init__(self, base_url: str):
        self.base_url = base_url

    def available_ids(self) -> list[str]:
        data = json_request(f"{self.base_url}/models")
        return [row["id"] for row in data["data"] if isinstance(row.get("id"), str)]

    def loaded_contexts(self) -> dict[str, int]:
        if not shutil.which("lms"):
            return {}
        result = subprocess.run(["lms", "ps"], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=15, check=False)
        if result.returncode:
            return {}
        contexts = {}
        for line in result.stdout.splitlines():
            match = re.match(r"^(\S+)\s+.+?\s+\d+(?:\.\d+)?\s+[GMK]B\s+(\d+)\s+\d+\s+", line)
            if match:
                contexts[match.group(1)] = int(match.group(2))
        return contexts

    def select(self, preference: str, model_id: str = "") -> LocalModel:
        ids = self.available_ids()
        matches = [model_id] if model_id else [i for i in ids if preference.casefold() in i.casefold()]
        if not matches or matches[0] not in ids:
            raise ValueError(f"Modelo nao encontrado no LM Studio: {model_id or preference}")
        if len(matches) > 1:
            raise ValueError(f"Preferencia ambigua: {matches}; defina model_id")
        identifier = matches[0]
        return LocalModel(identifier, self.loaded_contexts().get(identifier))

    def probe_capabilities(self, identifier: str) -> dict[str, bool]:
        """Sondas sintéticas locais, sem habilidades ou dados pessoais."""
        if identifier not in self.available_ids() or identifier not in self.loaded_contexts():
            raise ValueError("Carregue o modelo localmente antes de testar capacidades")
        common = {"model": identifier, "temperature": 0, "max_tokens": 512,
                  "stream": False}
        tool = {"type": "function", "function": {"name": "report_probe",
                "description": "Retorne somente o valor sintético ok.",
                "parameters": {"type": "object", "properties": {
                    "value": {"type": "string", "enum": ["ok"]}},
                    "required": ["value"], "additionalProperties": False}}}
        try:
            calls = json_request(self.base_url + "/chat/completions", payload={
                **common, "messages": [{"role": "user", "content": "Chame report_probe com value ok."}],
                "tools": [tool], "tool_choice": "auto"}, timeout=45)
            proposed = calls.get("choices", [{}])[0].get("message", {}).get("tool_calls") or []
        except LocalAPIError:
            proposed = []
        tool_ok = False
        if len(proposed) == 1:
            try:
                function = proposed[0]["function"]
                tool_ok = (function["name"] == "report_probe" and
                           json.loads(function["arguments"]) == {"value": "ok"})
            except (KeyError, ValueError, TypeError):
                pass
        schema = {"type": "object", "properties": {
            "value": {"type": "string", "enum": ["ok"]}},
            "required": ["value"], "additionalProperties": False}
        try:
            structured = json_request(self.base_url + "/chat/completions", payload={
                **common, "messages": [{"role": "user", "content": "Responda value ok em JSON."}],
                "response_format": {"type": "json_schema", "json_schema": {
                    "name": "capability_probe", "strict": True, "schema": schema}}}, timeout=45)
            json_ok = (json.loads(structured["choices"][0]["message"]["content"]) ==
                       {"value": "ok"})
        except (LocalAPIError, KeyError, IndexError, ValueError, TypeError):
            json_ok = False
        return {"tool_calling": tool_ok, "json_schema": json_ok}


LOCAL_SELECTION = ROOT / "data" / "luffy" / "models.toml"


def save_model_selection(role: str, identifier: str, path: Path = LOCAL_SELECTION) -> None:
    """Troca somente a seleção local; identidade e histórico ficam intactos."""
    if role not in ("conversation", "planner") or not identifier or "\n" in identifier:
        raise ValueError("Seleção de modelo inválida")
    import tomllib
    current = {}
    if path.is_file():
        with path.open("rb") as file:
            current = tomllib.load(file).get("models", {})
    current[role + "_id"] = identifier
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text("[models]\n" + "".join(
            f"{key} = {json.dumps(value)}\n" for key, value in sorted(current.items())),
            encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
