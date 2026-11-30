"""Inicia o gateway privado somente quando necessario para o modo de voz."""
import os
import subprocess
import time

from .config import ROOT
from .hermes import read_profile_key
from .http import LocalAPIError, json_request


def run_with_gateway(settings, voice_command, startup_timeout=60):
    key = read_profile_key(settings.profile_home)

    def ready():
        try:
            json_request(f"{settings.hermes_url}/models", key=key, timeout=2)
            return True
        except LocalAPIError:
            return False

    if ready():
        return voice_command()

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
