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
    planner_model_id: str = ""
    auto_start_lmstudio: bool = False
    auto_load_model: bool = False

    @property
    def profile_home(self) -> Path:
        return ROOT / "data" / "hermes" / "profiles" / self.profile_name


def load_settings(path: Path | None = None) -> Settings:
    with (path or ROOT / "config" / "default.toml").open("rb") as file:
        raw = tomllib.load(file)
    lm, hermes = raw["lmstudio"], raw["hermes"]
    selected = {}
    local_selection = ROOT / "data" / "luffy" / "models.toml"
    if path is None and local_selection.exists():
        with local_selection.open("rb") as file:
            selected = tomllib.load(file).get("models", {})
    auto_start = selected.get("auto_start_server", lm.get("auto_start_server", False))
    auto_load = selected.get("auto_load_model", lm.get("auto_load_model", False))
    if not isinstance(auto_start, bool) or not isinstance(auto_load, bool):
        raise ValueError("Opções automáticas do LM Studio devem ser booleanas")
    conversation_id = selected.get("conversation_id", lm["model_id"])
    planner_id = selected.get("planner_id", lm.get("planner_model_id", ""))
    if not isinstance(conversation_id, str) or not isinstance(planner_id, str):
        raise ValueError("Identificadores de modelo devem ser texto")
    settings = Settings(lm["base_url"].rstrip("/"), lm["model_preference"],
                        conversation_id, lm["context_length"],
                        hermes["base_url"].rstrip("/"), hermes["profile_name"],
                        hermes["api_port"], planner_id, auto_start, auto_load)
    for url in (settings.lmstudio_url, settings.hermes_url):
        if not (url.startswith("http://127.0.0.1:") or url.startswith("http://localhost:")):
            raise ValueError("Somente endpoints HTTP de loopback sao permitidos nesta versao")
    if not settings.profile_name.replace("-", "").isalnum():
        raise ValueError("Nome de perfil invalido")
    if settings.context_length < 64000:
        raise ValueError("O contexto configurado deve ter pelo menos 64000 tokens")
    return settings
