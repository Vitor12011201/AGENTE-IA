"""Inicia o gateway privado somente quando necessario para o modo de voz."""
import os
import shutil
import subprocess
import time
from urllib.parse import urlsplit

from .config import ROOT
from .hermes import read_profile_key
from .http import LocalAPIError, json_request
from .models import LMStudioCatalog


def ensure_lmstudio(settings, startup_timeout=60):
    """Somente inicia/carrega recursos locais quando a opção privada autoriza."""
    catalog = LMStudioCatalog(settings.lmstudio_url)

    def ready():
        try:
            catalog.available_ids()
            return True
        except LocalAPIError:
            return False

    binary = shutil.which("lms")
    if not ready():
        if not settings.auto_start_lmstudio:
            raise RuntimeError("LM Studio indisponível; inicie o servidor local ou configure auto_start_server")
        if not binary:
            raise RuntimeError("CLI lms não encontrada; não posso iniciar o servidor")
        port = urlsplit(settings.lmstudio_url).port
        result = subprocess.run([binary, "server", "start", "--bind", "127.0.0.1",
                                 "--port", str(port)], capture_output=True, timeout=20,
                                check=False)
        if result.returncode:
            raise RuntimeError("Não consegui iniciar o servidor LM Studio local")
        deadline = time.monotonic() + startup_timeout
        while not ready() and time.monotonic() < deadline:
            time.sleep(0.5)
        if not ready():
            raise RuntimeError("LM Studio não respondeu após inicialização local")
    model = catalog.select(settings.model_preference, settings.model_id)
    if model.context_length is not None and model.context_length < settings.context_length:
        raise RuntimeError("Modelo já carregado com contexto insuficiente; ajuste manualmente sem descarregá-lo")
    if model.context_length is None:
        if not settings.auto_load_model:
            raise RuntimeError("Modelo de conversa não carregado; carregue-o ou configure auto_load_model")
        if not binary:
            raise RuntimeError("CLI lms não encontrada; não posso carregar o modelo")
        result = subprocess.run([binary, "load", model.identifier,
                                 "--context-length", str(settings.context_length)],
                                capture_output=True, timeout=120, check=False)
        if result.returncode:
            raise RuntimeError("Não consegui carregar o modelo local já instalado")
        deadline = time.monotonic() + startup_timeout
        while time.monotonic() < deadline:
            if catalog.loaded_contexts().get(model.identifier, 0) >= settings.context_length:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Modelo carregado sem confirmar o contexto exigido")
    return model


def run_with_gateway(settings, voice_command, startup_timeout=120):
    ensure_lmstudio(settings, startup_timeout=startup_timeout)
    key = read_profile_key(settings.profile_home)

    def models_ready():
        try:
            json_request(f"{settings.hermes_url}/models", key=key, timeout=2)
            return True
        except LocalAPIError:
            return False

    def ready():
        if not models_ready():
            return False
        try:
            json_request(f"{settings.hermes_url}/toolsets", key=key, timeout=2)
            return True
        except LocalAPIError:
            return False

    if ready():
        return voice_command()

    if models_ready():
        deadline = time.monotonic() + startup_timeout
        while time.monotonic() < deadline:
            if ready():
                return voice_command()
            time.sleep(0.5)
        raise RuntimeError("API Hermes respondeu, mas /toolsets não ficou disponível")

    if not (settings.profile_home / "config.yaml").is_file():
        raise RuntimeError("Perfil nao preparado; execute 'personal-ai prepare'")
    env = os.environ.copy()
    env["HERMES_HOME"] = str(settings.profile_home)
    log_path = ROOT / "data" / "voice-gateway.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    with log_path.open("ab") as output:
        process = subprocess.Popen(["hermes", "gateway"], env=env, cwd=ROOT,
                                   stdin=subprocess.DEVNULL, stdout=output,
                                   stderr=subprocess.STDOUT, creationflags=flags)
        try:
            deadline = time.monotonic() + startup_timeout
            while time.monotonic() < deadline:
                if ready():
                    return voice_command()
                if process.poll() is not None:
                    raise RuntimeError(f"Gateway encerrou durante a partida; consulte {log_path}")
                time.sleep(0.5)
            raise RuntimeError(f"Gateway nao respondeu em {startup_timeout}s; consulte {log_path}")
        finally:
            if process.poll() is None:
                try:
                    stopped = subprocess.run(["hermes", "gateway", "stop"], env=env, cwd=ROOT,
                                             stdin=subprocess.DEVNULL, stdout=output,
                                             stderr=subprocess.STDOUT, timeout=20, check=False)
                    if stopped.returncode:
                        raise RuntimeError(f"Falha ao encerrar gateway; consulte {log_path}")
                    process.wait(timeout=10)
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    process.terminate()
                    process.wait(timeout=10)
