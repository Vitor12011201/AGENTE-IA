"""Inspecao de ambiente sem imprimir segredos ou dados pessoais."""
import platform
import shutil
import subprocess
from importlib.util import find_spec

from .config import Settings
from .models import LMStudioCatalog


def _version(command: list[str]) -> str:
    if not shutil.which(command[0]):
        return "ausente"
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=15, check=False)
        return (result.stdout or result.stderr).splitlines()[0].strip() if result.returncode == 0 else "erro"
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return "erro"


def diagnose(settings: Settings) -> list[str]:
    lines = [f"Sistema: {platform.platform()}",
             f"Python: {_version(['python', '--version'])}",
             f"Git: {_version(['git', '--version'])}",
             f"Hermes: {_version(['hermes', '--version'])}",
             f"LM Studio CLI: {_version(['lms', '--version'])}",
             f"pytest: {'disponivel' if find_spec('pytest') else 'ausente (opcional; use unittest)'}",
             f"Perfil isolado: {'preparado' if settings.profile_home.joinpath('config.yaml').is_file() else 'pendente'}"]
    catalog = LMStudioCatalog(settings.lmstudio_url)
    try:
        model = catalog.select(settings.model_preference, settings.model_id)
        lines.append(f"LM Studio: acessivel; modelo {model.identifier}; contexto ativo {model.context_length or 'desconhecido'}")
    except Exception as exc:
        lines.append(f"LM Studio: indisponivel ({exc})")
    try:
        from .http import json_request
        from .hermes import read_profile_key
        key = read_profile_key(settings.profile_home)
        json_request(f"{settings.hermes_url}/models", key=key, timeout=3)
        lines.append("API Hermes: acessivel")
    except Exception:
        lines.append("API Hermes: indisponivel")
    return lines
