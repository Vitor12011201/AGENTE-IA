"""Comandos de texto, voz, identidade, memoria e sessoes do Luffy."""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys

from .config import load_settings
from .diagnostics import diagnose
from .hermes import HermesClient, read_profile_key
from .models import LMStudioCatalog, save_model_selection
from .prepare import prepare


def _parser():
    parser = argparse.ArgumentParser(prog="personal-ai", description="Luffy, assistente pessoal local")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("doctor", "prepare", "serve", "chat", "integration", "voice",
                 "audio-devices", "voice-doctor", "voice-resources", "voice-download", "start-voice",
                 ):
        command = commands.add_parser(name)
        if name in ("chat", "voice", "start-voice"):
            command.add_argument("--debug-routing", action="store_true",
                                 help="Mostrar decisões de roteamento neste terminal; não salva transcrições")
            command.add_argument("--legacy-routing", action="store_true",
                                 help="Usar o roteador 0.4.3 sem o planejador")
    models = commands.add_parser("models", help="Modelos locais disponíveis e seleção privada")
    model_ops = models.add_subparsers(dest="operation", required=True)
    for name in ("list", "active"):
        model_ops.add_parser(name)
    probe = model_ops.add_parser("probe", help="Testar capacidades com dados sintéticos locais")
    probe.add_argument("id")
    selected = model_ops.add_parser("select")
    selected.add_argument("role", choices=("conversation", "planner"))
    selected.add_argument("id", help="Identificador exato de um modelo já carregado")
    identity = commands.add_parser("identity", help="Mostrar ou preparar identidade local")
    identity.add_argument("--init-local", action="store_true",
                          help="Copiar identidade padrao para arquivo privado, sem sobrescrever")
    memory = commands.add_parser("memory", help="Gerenciar memorias persistentes")
    mem_ops = memory.add_subparsers(dest="operation", required=True)
    mem_ops.add_parser("list")
    add = mem_ops.add_parser("add")
    add.add_argument("kind", choices=("fact", "preference"))
    add.add_argument("key")
    add.add_argument("value")
    edit = mem_ops.add_parser("edit")
    edit.add_argument("id", type=int)
    edit.add_argument("value")
    for name in ("remove", "clear"):
        op = mem_ops.add_parser(name)
        if name == "remove":
            op.add_argument("id", type=int)
        op.add_argument("--yes", action="store_true", help="Confirmar a operacao destrutiva")
    sessions = commands.add_parser("sessions", help="Gerenciar IDs de sessao Hermes")
    session_ops = sessions.add_subparsers(dest="operation", required=True)
    for name in ("list", "current", "new"):
        session_ops.add_parser(name)
    use = session_ops.add_parser("use")
    use.add_argument("id")
    skills = commands.add_parser("skills", help="Catalogo de habilidades locais")
    skill_ops = skills.add_subparsers(dest="operation", required=True)
    for name in ("list", "doctor"):
        skill_ops.add_parser(name)
    permissions = commands.add_parser("permissions", help="Politica de autorizacoes")
    permissions.add_subparsers(dest="operation", required=True).add_parser("list")
    activity = commands.add_parser("activity", help="Auditoria local sem parametros privados")
    activity.add_subparsers(dest="operation", required=True).add_parser("list")
    web = commands.add_parser("web", help="Pesquisa publica externa (preferencia privada)")
    web_ops = web.add_subparsers(dest="operation", required=True)
    for name in ("status", "enable", "disable"):
        web_ops.add_parser(name)
    voice_model = commands.add_parser("voice-model", help="Seleção privada do STT local")
    voice_ops = voice_model.add_subparsers(dest="operation", required=True)
    voice_ops.add_parser("active")
    voice_ops.add_parser("download-small-pt-br")
    selected_voice = voice_ops.add_parser("select")
    selected_voice.add_argument("model", choices=("base", "whisper-small-pt-br"))
    return parser


def _no_tools(settings, client):
    from .http import json_request
    toolsets = json_request(f"{settings.hermes_url}/toolsets", key=client.key, timeout=5)
    if (toolsets.get("platform") != "api_server"
            or not isinstance(toolsets.get("data"), list)
            or not toolsets["data"]
            or any(row.get("enabled") for row in toolsets["data"])):
        raise RuntimeError("API Hermes com ferramentas habilitadas; conversa recusada")


def _manage(args):
    from .identity import DEFAULT_IDENTITY, LOCAL_IDENTITY, load_identity
    from .memory import SQLiteMemoryStore
    from .sessions import SQLiteSessionStore
    if args.command in ("skills", "permissions", "activity"):
        from .skills.actions import app_paths, folder_paths, resolve_yt_dlp
        from .skills.catalog import build_registry
        from .skills.core import ActivityLog, PermissionManager
        from .skills.settings import load_skill_settings
        if args.command == "activity":
            rows = ActivityLog().list()
            print("\n".join(f"{date} | {skill} | {status} | {duration} ms | {reason} | "
                            f"confirmado={bool(confirmed)}"
                            for date, skill, status, duration, reason, confirmed in rows)
                  if rows else "Nenhuma atividade registrada.")
            return 0
        settings = load_skill_settings()
        registry = build_registry(settings)
        if args.command == "permissions":
            for skill in registry.list():
                print(f"{skill.identifier}: {PermissionManager().decision(skill).value}")
            print("Exclusao, instalacao, comandos arbitrarios, registro, credenciais, mensagens, "
                  "compras e alteracoes administrativas: BLOCKED")
            return 0
        if args.operation == "list":
            for skill in registry.list():
                print(f"{skill.identifier} | {skill.name} | {skill.permission.value} | "
                      f"risco={skill.risk} | dependencias={','.join(skill.dependencies) or 'nenhuma'}")
        else:
            for skill in registry.list():
                available, detail = skill.available()
                print(f"{skill.identifier}: {'disponivel' if available else 'indisponivel'} ({detail})")
            for name, path in app_paths(settings.apps).items():
                print(f"app {name}: {'encontrado' if path else 'ausente'}")
            for name, path in folder_paths().items():
                print(f"pasta {name}: {'encontrada' if path.is_dir() else 'ausente'}")
            print(f"app browser: navegador padrao solicitado pelo Windows")
            print(f"yt-dlp: {'encontrado' if resolve_yt_dlp(settings.yt_dlp_path) else 'ausente'}")
        return 0
    if args.command == "identity":
        if args.init_local:
            LOCAL_IDENTITY.parent.mkdir(parents=True, exist_ok=True)
            if not LOCAL_IDENTITY.exists():
                LOCAL_IDENTITY.write_text(DEFAULT_IDENTITY.read_text(encoding="utf-8"), encoding="utf-8")
            print(f"Identidade local pronta: {LOCAL_IDENTITY}")
            return 0
        print(f"Identidade ativa ({'local' if LOCAL_IDENTITY.is_file() else 'padrao'}):\n{load_identity()}")
        return 0
    if args.command == "memory":
        store = SQLiteMemoryStore()
        if args.operation == "list":
            rows = store.list()
            print("\n".join(f"{m.id}: {m.kind} | {m.key}: {m.value}" for m in rows) if rows
                  else "Nenhuma memoria persistente.")
        elif args.operation == "add":
            item = store.add(args.kind, args.key, args.value)
            print(f"Memoria {item.id} salva.")
        elif args.operation == "edit":
            store.edit(args.id, args.value)
            print(f"Memoria {args.id} atualizada.")
        elif args.operation in ("remove", "clear"):
            if not args.yes and input("Digite EXCLUIR para confirmar: ").strip() != "EXCLUIR":
                print("Operacao cancelada.")
                return 0
            if args.operation == "remove":
                print("Memoria removida." if store.remove(args.id) else "Memoria nao encontrada.")
            else:
                print(f"{store.clear()} memorias removidas.")
            print("O historico das sessoes Hermes pode ainda conter referencias anteriores.")
        return 0
    store = SQLiteSessionStore()
    if args.operation == "list":
        print("\n".join(f"{'*' if s.current else ' '} {s.id} ({s.created_at})" for s in store.list())
              or "Nenhuma sessao registrada.")
    elif args.operation == "current":
        print(store.current())
    elif args.operation == "new":
        print(store.new())
    elif args.operation == "use":
        print(store.use(args.id))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    trace = None
    if getattr(args, "debug_routing", False):
        from . import __version__
        from . import conversation
        from .skills import intent

        def trace(event, details):
            print("[roteamento] " + event + " " + json.dumps(details, ensure_ascii=False,
                                                              default=str), file=sys.stderr, flush=True)

        trace("runtime", {"version": __version__, "entry": sys.argv[0],
                          "python": sys.executable, "cli": __file__,
                          "conversation": conversation.__file__, "intent": intent.__file__})
    try:
        settings = load_settings()
        if args.command == "web":
            from .web_config import load_web_settings, set_web_enabled
            if args.operation != "status":
                set_web_enabled(args.operation == "enable")
            print("Pesquisa externa: " + ("habilitada" if load_web_settings().enabled else "desabilitada"))
            return 0
        if args.command == "models":
            catalog = LMStudioCatalog(settings.lmstudio_url)
            ids, loaded = catalog.available_ids(), catalog.loaded_contexts()
            if args.operation == "list":
                for identifier in ids:
                    print(f"{identifier} | " +
                          (f"carregado | contexto={loaded[identifier]}" if identifier in loaded
                           else "não carregado; capacidades não verificadas"))
            elif args.operation == "active":
                current = catalog.select(settings.model_preference, settings.model_id)
                print(f"Conversa: {current.identifier} | contexto={current.context_length or 'desconhecido'}")
                print(f"Planejamento: {settings.planner_model_id or current.identifier} | "
                      "adaptador=LM Studio tool calling")
            elif args.operation == "probe":
                print(json.dumps(catalog.probe_capabilities(args.id), ensure_ascii=False))
            else:
                if args.id not in ids or args.id not in loaded:
                    raise ValueError("Modelo não está carregado no LM Studio; carregue-o explicitamente antes")
                if args.role == "conversation" and loaded[args.id] < settings.context_length:
                    raise ValueError(f"Contexto ativo insuficiente: {loaded[args.id]} < {settings.context_length}")
                previous = settings.model_id or catalog.select(settings.model_preference).identifier
                if args.role == "planner" and not catalog.probe_capabilities(args.id)["tool_calling"]:
                    raise ValueError("Modelo não demonstrou tool calling local nesta sonda; seleção recusada")
                save_model_selection(args.role, args.id)
                print(f"Modelo de {args.role} selecionado localmente: {args.id}")
                if args.role == "conversation" and args.id != previous:
                    from .sessions import SQLiteSessionStore
                    print("Nova sessão criada; o histórico anterior foi preservado: " +
                          SQLiteSessionStore().new())
            return 0
        if args.command in ("identity", "memory", "sessions", "skills", "permissions", "activity"):
            return _manage(args)
        if args.command == "voice-model":
            from dataclasses import replace
            from .voice_config import load_audio_settings, set_stt_model
            if args.operation == "select":
                set_stt_model(args.model)
            elif args.operation == "download-small-pt-br":
                from .voice_download import download_small_ptbr
                print("EtMmohammedHafsati/pt__RodrigoFardin__whisper-small-pt-br__int8, "
                      "Apache-2.0, 249,3 MB, revisão d2e41f57; tokenizer do Base local.")
                if input("Digite BAIXAR para autorizar este download: ").strip() != "BAIXAR":
                    raise RuntimeError("Download cancelado")
                download_small_ptbr(replace(load_audio_settings(), stt_model="whisper-small-pt-br"))
            audio_settings = load_audio_settings()
            print(f"STT local: {audio_settings.stt_model} | {audio_settings.stt_device} | "
                  f"{audio_settings.stt_compute_type} | idioma {audio_settings.stt_language}")
            return 0
        if args.command == "doctor":
            print("\n".join(diagnose(settings)))
            return 0
        if args.command in ("audio-devices", "voice-doctor", "voice-resources", "voice-download"):
            from .voice_config import load_audio_settings
            from .voice_diagnostics import voice_doctor, voice_resources
            audio_settings = load_audio_settings()
            if args.command == "voice-resources":
                print("\n".join(voice_resources(audio_settings)))
            elif args.command == "voice-download":
                print("\n".join(voice_resources(audio_settings)))
                if input("Digite BAIXAR para autorizar estes downloads: ").strip() != "BAIXAR":
                    raise RuntimeError("Download cancelado")
                from .voice_download import download_resources
                download_resources(audio_settings)
            elif args.command == "voice-doctor":
                hermes_ok = "API Hermes: acessivel" in diagnose(settings)
                print("\n".join(voice_doctor(audio_settings, hermes_ok)))
            else:
                from .audio import list_devices
                print("\n".join(list_devices()))
            return 0
        if args.command == "prepare":
            home, model = prepare(settings)
            print(f"Perfil preparado: {home}\nModelo: {model}")
            return 0
        if not settings.profile_home.joinpath("config.yaml").is_file():
            raise RuntimeError("Execute 'personal-ai prepare' primeiro")
        if args.command == "serve":
            if not shutil.which("hermes"):
                raise RuntimeError("Hermes Agent ausente")
            env = os.environ.copy()
            env["HERMES_HOME"] = str(settings.profile_home)
            print(f"Iniciando Hermes no perfil {settings.profile_name}; Ctrl+C para parar", flush=True)
            return subprocess.call(["hermes", "gateway"], env=env)
        if args.command == "start-voice":
            from .launcher import run_with_gateway
            return run_with_gateway(settings, lambda: main(
                ["voice"] + (["--debug-routing"] if args.debug_routing else []) +
                (["--legacy-routing"] if args.legacy_routing else [])))
        catalog = LMStudioCatalog(settings.lmstudio_url)
        model = catalog.select(settings.model_preference, settings.model_id)
        planner_model = settings.planner_model_id or model.identifier
        if settings.planner_model_id and planner_model not in catalog.loaded_contexts():
            raise RuntimeError("Modelo de planejamento não está carregado no LM Studio")
        from .planner import LMStudioToolPlanner
        from .web import LMStudioWebSynthesizer, PublicResearchProvider, SafeWebClient, WebResearch
        from .web_config import load_web_settings
        web_settings = load_web_settings()
        web = WebResearch(PublicResearchProvider(SafeWebClient(
            timeout=web_settings.timeout_seconds,
            max_bytes=web_settings.max_response_bytes), trace=trace),
            enabled=web_settings.enabled, trace=trace)
        web_synthesizer = LMStudioWebSynthesizer(settings.lmstudio_url)
        planner = None if getattr(args, "legacy_routing", False) else LMStudioToolPlanner(
            settings.lmstudio_url, trace=trace)
        if trace:
            trace("models", {"conversation": model.identifier, "planner": planner_model,
                             "adapter": "lmstudio-tools" if planner else "legacy"})
        # Hermes v0.21.3 ignora o model isolado por padrão na API OpenAI compatível.
        # O provider explícito faz a seleção por pedido sem alterar o perfil.
        client = HermesClient(settings.hermes_url, read_profile_key(settings.profile_home),
                              provider="lmstudio")
        if args.command == "integration":
            _no_tools(settings, client)
            print(client.ask("Responda apenas: OK", model.identifier))
            return 0
        if args.command == "voice":
            from .audio import SoundDevicePlayer, SoundDeviceRecorder
            from .speech import FasterWhisperSTT, PiperTTS
            from .voice import State, VoiceConversation
            from .voice_config import load_audio_settings, stt_required_files
            audio_settings = load_audio_settings()
            if (not all((audio_settings.stt_path / name).is_file() for name in
                        stt_required_files(audio_settings.stt_model))
                    or not audio_settings.voice_path.is_file()
                    or not audio_settings.voice_path.with_suffix(".onnx.json").is_file()):
                raise RuntimeError("Modelos de audio ausentes; execute 'personal-ai voice-resources'")
            # Fail closed if the local profile drifted or this API exposes tools.
            prepare(settings, catalog)
            _no_tools(settings, client)
            from .conversation import LuffyConversation
            from .memory import SQLiteMemoryStore
            from .sessions import SQLiteSessionStore
            from .skills.catalog import build_coordinator
            skills = build_coordinator()
            conversation = LuffyConversation(client, SQLiteMemoryStore(), voice=True,
                                             skills=skills, trace=trace, planner=planner,
                                             planner_model=planner_model, web=web,
                                             web_synthesizer=web_synthesizer,
                                             on_progress=print,
                                             on_sources=lambda sources: print("Fontes:\n" + "\n".join(
                                                 f"[{s.identifier}] {s.title}: {s.url} "
                                                 f"(consulta: {s.retrieved_at})" for s in sources)))
            labels = {State.LISTENING: "Gravando... pressione Enter para finalizar.",
                      State.TRANSCRIBING: "Transcrevendo...", State.THINKING: "Processando...",
                      State.EXECUTING: "Executando habilidade autorizada...",
                      State.SPEAKING: "Reproduzindo resposta..."}
            session = VoiceConversation(SoundDeviceRecorder(audio_settings), FasterWhisperSTT(audio_settings),
                                        conversation, PiperTTS(audio_settings), SoundDevicePlayer(audio_settings),
                                        model.identifier, lambda state: print(labels[state]) if state in labels else None,
                                        lambda text: print(f"Voce: {text}"),
                                        lambda text: print(f"Assistente: {text}"),
                                        audio_settings.hermes_timeout_seconds)
            skills.on_executing = lambda: session._set(State.EXECUTING)
            session.session_id = SQLiteSessionStore().current()
            print("Luffy: modo de voz. Enter para comecar; /nova para nova conversa; /sair para encerrar.")
            while True:
                try:
                    command = input("Pronto> ").strip()
                    if command == "/sair":
                        return 0
                    if command == "/nova":
                        session.session_id = SQLiteSessionStore().new()
                        print(f"Nova conversa: {session.session_id}")
                        continue
                    transcript, _ = session.turn(lambda: input())
                    if not transcript:
                        print("Nenhuma fala reconhecida.")
                except (KeyboardInterrupt, EOFError):
                    print("\nModo de voz encerrado.")
                    return 0
                except Exception as exc:
                    print(f"Erro de voz: {exc}", file=sys.stderr)
                    continue
        _no_tools(settings, client)
        from .conversation import LuffyConversation
        from .memory import SQLiteMemoryStore
        from .sessions import SQLiteSessionStore
        from .skills.catalog import build_coordinator
        conversation = LuffyConversation(client, SQLiteMemoryStore(), skills=build_coordinator(),
                                         trace=trace, planner=planner,
                                         planner_model=planner_model, web=web,
                                         web_synthesizer=web_synthesizer,
                                         on_progress=print)
        session_store = SQLiteSessionStore()
        session_id = session_store.current()
        print("Luffy: conversa local. /nova inicia outra conversa; /sair encerra.")
        while True:
            try:
                message = input("Voce> ").strip()
            except EOFError:
                break
            if message == "/sair":
                break
            if message == "/nova":
                session_id = session_store.new()
                print(f"Nova conversa: {session_id}")
                continue
            if message:
                print(f"Luffy> {conversation.ask(message, model.identifier, session_id=session_id)}")
        return 0
    except (RuntimeError, ValueError, KeyError, IndexError, OSError, sqlite3.Error) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
