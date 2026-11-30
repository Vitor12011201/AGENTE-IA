"""Catalogo fechado de habilidades desta versao."""
import os

from .actions import (app_paths, folder_paths, open_app, open_folder, open_url,
                      resolve_yt_dlp, search_youtube, system_info, validate_term,
                      validate_url, youtube_search_page)
from .core import ActivityLog, Coordinator, Permission, Registry, Result, Skill, Status
from .intent import make_router
from .settings import SkillSettings, load_skill_settings


def _one(args: dict, key: str, choices: set[str]) -> dict:
    if set(args) != {key} or not isinstance(args[key], str) or args[key] not in choices:
        raise ValueError("Parametro fora do catalogo")
    return {key: args[key]}


def _url(args: dict) -> dict:
    if set(args) != {"url"}:
        raise ValueError("URL invalida")
    return {"url": validate_url(args["url"])}


def _term(args: dict) -> dict:
    if set(args) != {"term"}:
        raise ValueError("Termo invalido")
    return {"term": validate_term(args["term"])}


def _music_term(args: dict) -> dict:
    if not isinstance(args, dict) or not {"term"} <= set(args) or not set(args) <= {"term", "exclude_video_id"}:
        raise ValueError("Parametros de musica invalidos")
    term = validate_term(args["term"])
    parts = [part.strip() for part in term.split(",")]
    if len(parts) > 1 and parts[0].casefold() == parts[1].casefold():
        term = parts[0]
    checked = {"term": term}
    if "exclude_video_id" in args:
        from .actions import VIDEO_ID
        video_id = args["exclude_video_id"]
        if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id):
            raise ValueError("Identificador de video invalido")
        checked["exclude_video_id"] = video_id
    return checked


def _volume(args: dict) -> dict:
    if set(args) != {"command", "percent"} or not isinstance(args["command"], str):
        raise ValueError("Comando de volume invalido")
    if args["command"] not in {"aumenta", "diminui", "silencia", "muta", "define", "ajusta",
                               "restaura", "consulta", "mostra"}:
        raise ValueError("Comando de volume fora da politica")
    value = args["percent"]
    if value is not None and (not isinstance(value, int) or not 0 <= value <= 100):
        raise ValueError("Volume deve estar entre 0 e 100")
    return args


def build_registry(settings: SkillSettings | None = None) -> Registry:
    settings = settings or load_skill_settings()
    registry = Registry()
    sites = {key: validate_url(url) for key, url in settings.sites.items()}

    def add(identifier, name, description, category, risk, permission, parameters,
            dependencies, timeout, available, validate, execute, preview):
        registry.register(Skill(identifier, name, description, category, risk, permission,
                                parameters, dependencies, timeout, available, validate, execute, preview))

    add("site.known", "Abrir site conhecido", "Abre URL do catalogo no navegador padrao.",
        "browser", "low", Permission.SAFE_ACTION, {"site": "alias do catalogo"}, (), 10,
        lambda: (True, "navegador padrao solicitado"),
        lambda a: _one(a, "site", set(sites)),
        lambda a: open_url(sites[a["site"]], "site.known"),
        lambda a: f"abrir {a['site']} no navegador")
    add("site.url", "Abrir URL explicita", "Abre URL HTTP(S) apos confirmacao.",
        "browser", "medium", Permission.CONFIRMATION_REQUIRED, {"url": "HTTP(S) validado"}, (), 10,
        lambda: (True, "navegador padrao solicitado"), _url,
        lambda a: open_url(a["url"], "site.url"),
        lambda a: f"abrir {a['url']} no navegador")
    add("site.search", "Abrir pesquisa YouTube", "Abre pagina de resultados sem escolher video.",
        "browser", "low", Permission.SAFE_ACTION, {"term": "consulta de busca"}, (), 10,
        lambda: (True, "navegador padrao solicitado"), _term,
        lambda a: open_url(youtube_search_page(a["term"]), "site.search"),
        lambda a: "abrir pagina de pesquisa do YouTube")

    def music(a):
        trace = getattr(registry, "trace", lambda event, details: None)
        executable = resolve_yt_dlp(settings.yt_dlp_path)
        if executable is None:
            return Result(Status.UNAVAILABLE, "music.youtube", "yt-dlp não encontrado.",
                          reason="yt_dlp_missing")
        try:
            found = search_youtube(a["term"], executable, music=True,
                                   exclude_ids=(a["exclude_video_id"],) if "exclude_video_id" in a else (),
                                   trace=trace)
        except TimeoutError:
            return Result(Status.TIMEOUT, "music.youtube", "A pesquisa do YouTube excedeu o tempo limite.",
                          reason="search_timeout")
        except (RuntimeError, OSError, ValueError):
            return Result(Status.FAILURE, "music.youtube",
                          "Não consegui pesquisar no YouTube. Verifique a conexão e tente novamente.",
                          reason="search_failed")
        if found is None:
            return Result(Status.FAILURE, "music.youtube",
                          "Nenhum vídeo específico encontrado. Você pode pedir para abrir a pesquisa no YouTube por esse termo.",
                          {"search_url": youtube_search_page(a["term"])}, reason="no_results")
        title, url = found
        opened = open_url(url, "music.youtube")
        if opened.status != Status.SUCCESS:
            return Result(Status.FAILURE, "music.youtube",
                          f"Encontrei '{title}', mas não consegui solicitar a abertura do vídeo.",
                          reason="browser_rejected")
        return Result(Status.SUCCESS, "music.youtube",
                      f"Encontrei '{title}' e abri o endereço no navegador. Não consigo confirmar se começou a tocar.",
                      {"title": title, "url": url})

    add("music.youtube", "Pesquisar musica", "Consulta yt-dlp sem download e abre um video real.",
        "media", "low", Permission.SAFE_ACTION, {"term": "artista ou musica"}, ("yt-dlp", "internet"), 25,
        lambda: (resolve_yt_dlp(settings.yt_dlp_path) is not None,
                 "yt-dlp encontrado" if resolve_yt_dlp(settings.yt_dlp_path) else "yt-dlp ausente"),
        _music_term, music, lambda a: f"pesquisar video por {a['term']}")
    add("app.open", "Abrir aplicativo", "Inicia executavel autorizado, sem argumentos livres.",
        "windows", "low", Permission.SAFE_ACTION, {"app": "alias autorizado"}, ("Windows",), 10,
        lambda: (os.name == "nt", "Windows necessario" if os.name != "nt" else "Windows disponivel"),
        lambda a: _one(a, "app", {"steam", "vscode", "calculator", "notepad", "explorer", "lmstudio", "browser"}),
        lambda a: open_app(a["app"], app_paths(settings.apps).get(a["app"])),
        lambda a: f"iniciar aplicativo {a['app']}")
    add("folder.open", "Abrir pasta autorizada", "Abre pasta conhecida sem ler seus arquivos.",
        "windows", "low", Permission.SAFE_ACTION, {"folder": "downloads, documents ou project"},
        ("Windows",), 10,
        lambda: (os.name == "nt", "Windows necessario" if os.name != "nt" else "Windows disponivel"),
        lambda a: _one(a, "folder", set(folder_paths())),
        lambda a: open_folder(a["folder"]), lambda a: f"abrir pasta {a['folder']}")

    def all_info(a):
        if a["metric"] != "all":
            return system_info(a["metric"])
        results = [system_info(metric) for metric in ("cpu", "ram", "disk", "gpu")]
        status = Status.SUCCESS if all(r.status == Status.SUCCESS for r in results) else Status.UNAVAILABLE
        return Result(status, "system.info", " ".join(r.message for r in results),
                      {"metrics": [r.data for r in results]},
                      reason="partial_metrics" if status != Status.SUCCESS else "")

    add("system.info", "Informacoes do sistema", "Consulta CPU, RAM, disco e GPU sem alteracoes.",
        "system", "none", Permission.READ_ONLY, {"metric": "cpu, ram, disk, gpu ou all"},
        ("Windows",), 10,
        lambda: (os.name == "nt", "Windows necessario" if os.name != "nt" else "Windows disponivel"),
        lambda a: _one(a, "metric", {"cpu", "ram", "disk", "gpu", "all"}),
        all_info, lambda a: f"consultar {a['metric']}")
    add("volume.control", "Controle de volume", "Reservado ate existir backend Core Audio confiavel.",
        "audio", "medium", Permission.SAFE_ACTION, {"command": "acao", "percent": "0..100 opcional"},
        ("backend Core Audio",), 10,
        lambda: (False, "backend Core Audio confiavel nao disponivel sem nova dependencia"),
        _volume,
        lambda a: Result(Status.UNAVAILABLE, "volume.control", "Controle de volume indisponível.",
                         reason="core_audio_unavailable"),
        lambda a: "alterar volume do sistema")
    return registry


def build_coordinator(*, audit: ActivityLog | None = None, settings: SkillSettings | None = None,
                      on_executing=None) -> Coordinator:
    settings = settings or load_skill_settings()
    coordinator = Coordinator(build_registry(settings), make_router(set(settings.sites)),
                              audit or ActivityLog(), on_executing=on_executing)
    coordinator.site_names = set(settings.sites)
    return coordinator
