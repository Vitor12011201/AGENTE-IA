"""Executores pequenos, sem shell nem codigo fornecido pelo modelo."""
import ctypes
from ctypes import wintypes
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import unicodedata
from urllib.parse import parse_qsl, quote, urlsplit, urlunsplit
import webbrowser

from ..config import ROOT
from .core import Result, Status


VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


def validate_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 2048 or not value:
        raise ValueError("URL invalida")
    if any(c.isspace() or ord(c) < 32 for c in value) or any(c in value for c in "\\`'\";{}|<>$()"):
        raise ValueError("URL contem caracteres proibidos")
    if "&&" in value:
        raise ValueError("URL contem comando disfarçado")
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError("Protocolo ou host invalido")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Credenciais na URL nao sao permitidas")
    if any(key.casefold() in {"token", "access_token", "api_key", "apikey", "password", "secret", "key"}
           for key, _ in parse_qsl(parts.query, keep_blank_values=True)):
        raise ValueError("Credenciais na consulta da URL nao sao permitidas")
    host = parts.hostname.lower().rstrip(".")
    if "." not in host or re.fullmatch(r"[0-9.]+", host):
        raise ValueError("Host invalido")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Host local nao permitido")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError("Endereco de rede privada nao permitido")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("Porta invalida") from exc
    if port is not None and port not in (80, 443):
        raise ValueError("Porta fora da politica")
    if parts.scheme.lower() == "http" and port == 443:
        raise ValueError("Porta incoerente")
    if parts.scheme.lower() == "https" and port == 80:
        raise ValueError("Porta incoerente")
    return urlunsplit((parts.scheme.lower(), parts.netloc, parts.path, parts.query, parts.fragment))


def validate_term(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Termo invalido")
    value = value.strip().rstrip(".!?")
    if not 2 <= len(value) <= 100 or any(ord(c) < 32 for c in value):
        raise ValueError("Termo invalido")
    if value.casefold() in ("uma musica", "uma música", "um artista", "o artista que eu indicar",
                            "artista que eu indicar"):
        raise ValueError("Termo ambiguo")
    return value


def open_url(url: str, skill_id: str) -> Result:
    if webbrowser.open(url, new=2):
        return Result(Status.SUCCESS, skill_id,
                      "Solicitei a abertura do endereço no navegador. Não consigo confirmar se a página carregou.",
                      {"url": url})
    return Result(Status.FAILURE, skill_id, "O navegador não confirmou a solicitação de abertura.",
                  reason="browser_rejected")


def resolve_yt_dlp(configured: Path | None) -> Path | None:
    if configured:
        return configured if configured.is_file() else None
    found = shutil.which("yt-dlp")
    if found and Path(found).is_file():
        return Path(found)
    package_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if package_root.is_dir():
        for folder in package_root.glob("yt-dlp.yt-dlp_*"):
            candidate = folder / "yt-dlp.exe"
            if candidate.is_file():
                return candidate
    return None


def search_youtube(term: str, executable: Path, timeout: float = 25, *, music: bool = False,
                   exclude_ids=(), trace=None) -> tuple[str, str] | None:
    trace = trace or (lambda event, details: None)
    query_term = _join_initials(term) if music else term
    query = (query_term if not music or re.search(r"\b(?:musica|clipe|audio|letra)\b",
                                                  _plain(query_term)) else query_term + " música")
    search = ("ytsearch10:" if music else "ytsearch5:") + query
    trace("music_search", {"term": term, "query": search, "external_config": "ignored"})
    try:
        completed = subprocess.run([str(executable), "--ignore-config", "--no-download",
                                    "--flat-playlist", "--dump-single-json", "--no-warnings",
                                    "--socket-timeout", "10", "--", search],
                                   shell=False, capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("Pesquisa excedeu o tempo limite") from exc
    if completed.returncode:
        raise RuntimeError("Pesquisa do YouTube falhou ou a internet esta indisponivel")
    try:
        payload = json.loads(completed.stdout)
    except (ValueError, TypeError) as exc:
        raise RuntimeError("Resposta do yt-dlp invalida") from exc
    wanted = _words(term) - {"musica", "official", "oficial", "audio", "video", "clipe",
                             "uma", "um", "do", "da", "de", "para", "por", "outra", "outro"}
    if not wanted:
        trace("music_selected", {"reason": "missing_search_terms"})
        return None
    candidates = []
    for entry in payload.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        video_id, title = entry.get("id"), entry.get("title")
        if not (isinstance(video_id, str) and VIDEO_ID.fullmatch(video_id)
                and isinstance(title, str) and title.strip()):
            continue
        clean_title = re.sub(r"[\x00-\x1f\x7f]", " ", title).strip()[:200]
        channel = entry.get("channel") or entry.get("uploader") or ""
        channel = re.sub(r"[\x00-\x1f\x7f]", " ", channel).strip()[:100] if isinstance(channel, str) else ""
        title_words, channel_words = _words(clean_title), _words(channel)
        missing = wanted - title_words - channel_words
        negative = bool(_words(clean_title) & {"quiz", "react", "reaction", "entrevista", "tutorial",
                                               "gameplay", "macaquiz", "podcast", "futebol", "jogadores"})
        evidence = (bool(_words(clean_title) & {"oficial", "official", "clipe", "audio", "letra",
                                                "lyrics", "remix", "funk", "music"}) or
                    " - " in clean_title or wanted <= channel_words or
                    "music" in (entry.get("categories") or []))
        reason = ("previous_video" if video_id in exclude_ids else
                  "missing_artist_terms" if missing else
                  "non_music_content" if negative or not evidence else "relevant")
        score = (5 * len(wanted & title_words) + 3 * len(wanted & channel_words) +
                 (3 if evidence else 0) + (2 if "oficial" in title_words or "official" in title_words else 0))
        candidates.append((score, clean_title, channel, video_id, reason))
    trace("music_candidates", {"candidates": [
        {"id": video_id, "title": title, "channel": channel, "score": score, "reason": reason}
        for score, title, channel, video_id, reason in candidates]})
    relevant = [candidate for candidate in candidates if candidate[4] == "relevant" and candidate[0] >= 8]
    if relevant:
        score, title, channel, video_id, _ = max(relevant, key=lambda row: row[0])
        trace("music_selected", {"id": video_id, "title": title, "channel": channel,
                                 "score": score, "criterion": "all_artist_terms_and_music_evidence"})
        return title, "https://www.youtube.com/watch?v=" + video_id
    trace("music_selected", {"reason": "no_relevant_result"})
    return None


def _plain(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(c))


def _join_initials(value: str) -> str:
    return re.sub(r"\b(?:[a-zA-Z]\.\s*)+[a-zA-Z]\.(?=\s|$)",
                  lambda match: "".join(re.findall(r"[a-zA-Z]", match.group())), value)


def _words(value: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]+", _join_initials(_plain(value)))
            if len(word) >= 2}


def youtube_search_page(term: str) -> str:
    return "https://www.youtube.com/results?search_query=" + quote(term)


def _registry_lm_studio() -> Path | None:
    if os.name != "nt":
        return None
    try:
        import winreg
        base = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as root:
            for index in range(winreg.QueryInfoKey(root)[0]):
                with winreg.OpenKey(root, winreg.EnumKey(root, index)) as key:
                    try:
                        name = winreg.QueryValueEx(key, "DisplayName")[0]
                        icon = winreg.QueryValueEx(key, "DisplayIcon")[0]
                    except OSError:
                        continue
                    if isinstance(name, str) and name.startswith("LM Studio") and isinstance(icon, str):
                        candidate = Path(icon.removesuffix(",0").strip('"'))
                        if candidate.is_file() and candidate.name.casefold() == "lm studio.exe":
                            return candidate
    except OSError:
        return None
    return None


def app_paths(overrides: dict[str, Path]) -> dict[str, Path | None]:
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    program_x86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    candidates = {
        "steam": [program_x86 / "Steam" / "Steam.exe"],
        "vscode": [local / "Programs" / "Microsoft VS Code" / "Code.exe"],
        "calculator": [windir / "System32" / "calc.exe"],
        "notepad": [windir / "System32" / "notepad.exe"],
        "explorer": [windir / "explorer.exe"],
        "lmstudio": [_registry_lm_studio(), local / "Programs" / "LM Studio" / "LM Studio.exe"],
    }
    result = {}
    for key, options in candidates.items():
        choices = [overrides[key]] if key in overrides else options
        result[key] = next((p for p in choices if p is not None and p.is_file()), None)
    return result


def open_app(app: str, path: Path | None) -> Result:
    if app == "browser":
        return open_url("about:blank", "app.open")
    if path is None:
        return Result(Status.UNAVAILABLE, "app.open", "Não encontrei esse aplicativo autorizado.",
                      reason="app_not_found")
    try:
        process = subprocess.Popen([str(path)], shell=False, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return Result(Status.FAILURE, "app.open", "Falha ao iniciar o aplicativo.", reason="spawn_failed")
    return Result(Status.SUCCESS, "app.open", "Iniciei o processo do aplicativo. Não confirmei a janela.",
                  {"pid": process.pid})


def folder_paths() -> dict[str, Path]:
    home = Path.home()
    folders = {"downloads": home / "Downloads", "documents": home / "Documents", "project": ROOT}
    if os.name == "nt":
        try:
            import winreg
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                for name, entry in (("downloads", "{374DE290-123F-4565-9164-39C4925E467B}"),
                                    ("documents", "Personal")):
                    try:
                        raw = winreg.QueryValueEx(key, entry)[0]
                        if isinstance(raw, str):
                            folders[name] = Path(os.path.expandvars(raw))
                    except OSError:
                        pass
        except OSError:
            pass
    return folders


def open_folder(folder: str) -> Result:
    path = folder_paths().get(folder)
    if path is None or not path.is_dir():
        return Result(Status.UNAVAILABLE, "folder.open", "Pasta autorizada não encontrada.",
                      reason="folder_not_found")
    try:
        os.startfile(str(path))
    except (AttributeError, OSError):
        return Result(Status.FAILURE, "folder.open", "Não consegui solicitar a abertura da pasta.",
                      reason="folder_open_failed")
    return Result(Status.SUCCESS, "folder.open", "Solicitei a abertura da pasta autorizada.")


def _powershell_json(script: str, timeout: float = 8):
    completed = subprocess.run(["powershell", "-NoProfile", "-Command", script], shell=False,
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, check=False)
    if completed.returncode:
        raise RuntimeError("Consulta do Windows falhou")
    return json.loads(completed.stdout)


def memory_usage() -> tuple[int, int]:
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    state = MEMORYSTATUSEX()
    state.dwLength = ctypes.sizeof(state)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
        raise OSError("GlobalMemoryStatusEx falhou")
    return state.ullTotalPhys, state.ullTotalPhys - state.ullAvailPhys


def cpu_percent(interval: float = 0.15) -> float:
    class FILETIME(ctypes.Structure):
        _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]
    def sample():
        idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel),
                                                     ctypes.byref(user)):
            raise OSError("GetSystemTimes falhou")
        value = lambda item: (item.high << 32) | item.low
        return value(idle), value(kernel) + value(user)
    idle1, total1 = sample()
    time.sleep(interval)
    idle2, total2 = sample()
    total = total2 - total1
    if total <= 0:
        raise OSError("Amostra de CPU invalida")
    return max(0.0, min(100.0, (1 - (idle2 - idle1) / total) * 100))


def system_info(metric: str) -> Result:
    try:
        if metric == "cpu":
            value = cpu_percent()
            return Result(Status.SUCCESS, "system.info", f"Uso de CPU na amostra: {round(value)}%.",
                          {"percent": value})
        if metric == "ram":
            total, used = memory_usage()
            gib = 1024 ** 3
            return Result(Status.SUCCESS, "system.info",
                          f"RAM: {used/gib:.1f} de {total/gib:.1f} GiB em uso.",
                          {"total_bytes": total, "used_bytes": used})
        if metric == "disk":
            disk = shutil.disk_usage(ROOT.anchor)
            gib = 1024 ** 3
            return Result(Status.SUCCESS, "system.info", f"Disco do sistema: {disk.free/gib:.1f} GiB livres.",
                          {"free_bytes": disk.free, "total_bytes": disk.total})
        if metric == "gpu":
            nvidia = shutil.which("nvidia-smi")
            if nvidia:
                completed = subprocess.run([nvidia, "--query-gpu=name,memory.total,memory.used",
                                            "--format=csv,noheader,nounits"], shell=False,
                                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                                           timeout=8, check=False)
                if completed.returncode == 0 and completed.stdout.strip():
                    line = completed.stdout.splitlines()[0].split(",")
                    if len(line) == 3:
                        name, total, used = [part.strip() for part in line]
                        return Result(Status.SUCCESS, "system.info",
                                      f"GPU: {name}; VRAM: {used} de {total} MiB em uso.",
                                      {"name": name, "vram_total_mib": int(total), "vram_used_mib": int(used)})
            name = _powershell_json("(Get-CimInstance Win32_VideoController | Select-Object -First 1 -ExpandProperty Name)")
            return Result(Status.SUCCESS, "system.info",
                          f"GPU: {name}. VRAM indisponível por uma fonte confiável.", {"name": name})
    except subprocess.TimeoutExpired:
        return Result(Status.TIMEOUT, "system.info", "Consulta do sistema excedeu o tempo limite.",
                      reason="system_timeout")
    except (OSError, ValueError, RuntimeError, TypeError):
        return Result(Status.UNAVAILABLE, "system.info", "Essa medição do sistema está indisponível.",
                      reason="measurement_unavailable")
    return Result(Status.BLOCKED, "system.info", "Métrica não autorizada.", reason="invalid_metric")
