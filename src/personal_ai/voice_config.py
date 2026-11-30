"""Opcoes de audio independentes da configuracao do modelo de linguagem."""
from dataclasses import dataclass
from pathlib import Path
import re
import tomllib

from .config import ROOT


@dataclass(frozen=True)
class AudioSettings:
    input_device: int
    output_device: int
    capture_rate: int
    max_record_seconds: int
    record_timeout_seconds: int
    hermes_timeout_seconds: int
    stt_backend: str
    stt_model: str
    stt_language: str
    stt_device: str
    stt_compute_type: str
    tts_backend: str
    tts_voice: str
    speech_speed: float
    models_dir: Path

    @property
    def stt_path(self) -> Path:
        return self.models_dir / "stt" / self.stt_model

    @property
    def voice_path(self) -> Path:
        return self.models_dir / "tts" / f"{self.tts_voice}.onnx"


def load_audio_settings(path: Path | None = None) -> AudioSettings:
    with (path or ROOT / "config" / "default.toml").open("rb") as file:
        raw = tomllib.load(file)["audio"]
    models_dir = (ROOT / raw["models_dir"]).resolve()
    if not models_dir.is_relative_to((ROOT / "data").resolve()):
        raise ValueError("models_dir deve ficar dentro de data/")
    if not 0 < raw["record_timeout_seconds"] <= raw["max_record_seconds"] <= 600 or raw["capture_rate"] < 8000:
        raise ValueError("Limites de gravacao invalidos")
    if not 1 <= raw["hermes_timeout_seconds"] <= 600:
        raise ValueError("Timeout Hermes invalido")
    if not 0.5 <= raw["speech_speed"] <= 2.0:
        raise ValueError("speech_speed deve estar entre 0.5 e 2.0")
    if raw["stt_backend"] != "faster-whisper" or raw["tts_backend"] != "piper":
        raise ValueError("Backend de voz nao implementado")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", raw["stt_model"]) or not re.fullmatch(r"[A-Za-z0-9_-]+", raw["tts_voice"]):
        raise ValueError("Nome de modelo de audio invalido")
    return AudioSettings(raw["input_device"], raw["output_device"], raw["capture_rate"],
                         raw["max_record_seconds"], raw["record_timeout_seconds"], raw["hermes_timeout_seconds"],
                         raw["stt_backend"], raw["stt_model"], raw["stt_language"],
                         raw["stt_device"], raw["stt_compute_type"], raw["tts_backend"],
                         raw["tts_voice"], raw["speech_speed"], models_dir)
