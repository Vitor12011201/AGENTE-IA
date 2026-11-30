"""Catalogo versionado com personalizacoes privadas opcionais."""
from dataclasses import dataclass
from pathlib import Path
import re
import tomllib

from ..config import ROOT


DEFAULT = ROOT / "config" / "skills.toml"
LOCAL = ROOT / "data" / "luffy" / "skills.toml"
APP_IDS = {"steam", "vscode", "calculator", "notepad", "explorer", "lmstudio", "browser"}


@dataclass(frozen=True)
class SkillSettings:
    sites: dict[str, str]
    apps: dict[str, Path]
    yt_dlp_path: Path | None


def load_skill_settings(default: Path = DEFAULT, local: Path = LOCAL) -> SkillSettings:
    with default.open("rb") as file:
        base = tomllib.load(file)
    override = {}
    if local.is_file():
        with local.open("rb") as file:
            override = tomllib.load(file)
    sites = dict(base.get("sites", {}))
    local_sites = override.get("sites", {})
    if not isinstance(local_sites, dict):
        raise ValueError("Catalogo local de sites invalido")
    sites.update(local_sites)
    if not sites or any(not isinstance(k, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{1,29}", k)
                        or not isinstance(v, str) for k, v in sites.items()):
        raise ValueError("Catalogo de sites invalido")
    apps = override.get("apps", {})
    if not isinstance(apps, dict) or any(k not in APP_IDS or not isinstance(v, str) for k, v in apps.items()):
        raise ValueError("Catalogo local de aplicativos invalido")
    app_paths = {}
    for key, value in apps.items():
        path = Path(value)
        if not path.is_absolute() or path.suffix.casefold() != ".exe":
            raise ValueError(f"Caminho autorizado invalido para {key}")
        app_paths[key] = path
    tools = override.get("tools", {})
    if not isinstance(tools, dict):
        raise ValueError("Configuracao local de ferramentas invalida")
    tool_path = tools.get("yt_dlp_path", base.get("tools", {}).get("yt_dlp_path", ""))
    if not isinstance(tool_path, str):
        raise ValueError("Caminho do yt-dlp invalido")
    yt_path = Path(tool_path) if tool_path else None
    if yt_path and (not yt_path.is_absolute() or yt_path.suffix.casefold() != ".exe"):
        raise ValueError("Caminho do yt-dlp deve ser .exe absoluto")
    return SkillSettings(sites, app_paths, yt_path)
