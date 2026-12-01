"""Transporte oficial OpenAI compativel do servidor API do Hermes."""
from pathlib import Path

from .http import LocalAPIError, json_request


def read_profile_key(home: Path) -> str:
    env_file = home / ".env"
    if not env_file.is_file():
        raise LocalAPIError("Perfil nao preparado; execute 'personal-ai prepare'")
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("API_SERVER_KEY="):
            return line.partition("=")[2].strip()
    raise LocalAPIError("API_SERVER_KEY ausente no perfil")


class HermesClient:
    def __init__(self, base_url: str, key: str, *, provider: str | None = None):
        self.base_url, self.key, self.provider = base_url, key, provider

    def ask(self, message: str, model: str = "hermes-agent", *, session_id: str | None = None,
            timeout: int = 180, system_prompt: str | None = None) -> str:
        if session_id is not None and (not session_id or len(session_id) > 128 or not session_id.isascii()
                                       or not all(c.isalnum() or c in "-_" for c in session_id)):
            raise ValueError("Identificador de sessao invalido")
        messages = ([{"role": "system", "content": system_prompt}] if system_prompt else [])
        messages.append({"role": "user", "content": message})
        payload = {"model": model, "messages": messages, "stream": False}
        if self.provider:
            payload["provider"] = self.provider
        result = json_request(f"{self.base_url}/chat/completions", key=self.key,
                              payload=payload, timeout=timeout,
                              extra_headers={"X-Hermes-Session-Id": session_id} if session_id else None)
        choice = result["choices"][0]
        if choice.get("finish_reason") in ("error", "cancelled"):
            raise LocalAPIError(f"Hermes encerrou sem resposta valida: {choice.get('finish_reason')}")
        content = choice["message"]["content"]
        if not isinstance(content, str):
            raise LocalAPIError("Resposta textual ausente")
        return content
