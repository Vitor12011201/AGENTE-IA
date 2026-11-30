"""Descoberta de modelos: id da API e janela ativa da CLI do LM Studio."""
from dataclasses import dataclass
import re
import shutil
import subprocess

from .http import json_request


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
