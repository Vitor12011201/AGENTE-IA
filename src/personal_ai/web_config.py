"""Preferencia privada de pesquisa externa, independente da configuracao versionada."""
from dataclasses import dataclass
from pathlib import Path
import re
import tomllib

from .config import ROOT


PRIVATE_WEB_CONFIG = ROOT / "data" / "luffy" / "web.toml"


@dataclass(frozen=True)
class WebSettings:
    enabled: bool = False
    timeout_seconds: int = 8
    max_response_bytes: int = 300_000


def load_web_settings(path: Path | None = None) -> WebSettings:
    with (ROOT / "config" / "default.toml").open("rb") as file:
        defaults = tomllib.load(file).get("web", {})
    private = path or PRIVATE_WEB_CONFIG
    if private.exists():
        with private.open("rb") as file:
            override = tomllib.load(file).get("web", {})
    else:
        override = {}
    enabled = override.get("enabled", defaults.get("enabled", False))
    timeout = override.get("timeout_seconds", defaults.get("timeout_seconds", 8))
    limit = override.get("max_response_bytes", defaults.get("max_response_bytes", 300_000))
    if not isinstance(enabled, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 30 or \
            not isinstance(limit, int) or not 10_000 <= limit <= 500_000:
        raise ValueError("Configuracao de pesquisa web invalida")
    return WebSettings(enabled, timeout, limit)


def set_web_enabled(enabled: bool, path: Path | None = None) -> None:
    target = path or PRIVATE_WEB_CONFIG
    target.parent.mkdir(parents=True, exist_ok=True)
    value = "enabled = " + ("true" if enabled else "false") + "\n"
    if not target.exists():
        target.write_text("[web]\n" + value, encoding="utf-8")
        return
    lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if line.strip() == "[web]"), None)
    if start is None:
        lines.extend(["\n[web]\n", value])
    else:
        end = next((i for i in range(start + 1, len(lines))
                    if lines[i].lstrip().startswith("[")), len(lines))
        existing = next((i for i in range(start + 1, end)
                         if re.match(r"\s*enabled\s*=", lines[i])), None)
        if existing is None:
            lines.insert(start + 1, value)
        else:
            lines[existing] = value
    target.write_text("".join(lines), encoding="utf-8")
