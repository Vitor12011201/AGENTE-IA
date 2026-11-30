"""Configuracao publica; segredos vivem somente no perfil privado."""
from dataclasses import dataclass
from pathlib import Path
import tomllib


ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    lmstudio_url: str
    model_preference: str
    model_id: str
    context_length: int
    hermes_url: str
    profile_name: str
    api_port: int

    @property
    def profile_home(self) -> Path:
        return ROOT / "data" / "hermes" / "profiles" / self.profile_name


def load_settings(path: Path | None = None) -> Settings:
    with (path or ROOT / "config" / "default.toml").open("rb") as file:
        raw = tomllib.load(file)
    lm, hermes = raw["lmstudio"], raw["hermes"]
    settings = Settings(lm["base_url"].rstrip("/"), lm["model_preference"],
                        lm["model_id"], lm["context_length"],
                        hermes["base_url"].rstrip("/"), hermes["profile_name"],
                        hermes["api_port"])
    for url in (settings.lmstudio_url, settings.hermes_url):
        if not (url.startswith("http://127.0.0.1:") or url.startswith("http://localhost:")):
            raise ValueError("Somente endpoints HTTP de loopback sao permitidos nesta versao")
    if not settings.profile_name.replace("-", "").isalnum():
        raise ValueError("Nome de perfil invalido")
    if settings.context_length < 64000:
        raise ValueError("O contexto configurado deve ter pelo menos 64000 tokens")
    return settings
