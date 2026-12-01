"""Opcoes de audio independentes da configuracao do modelo de linguagem."""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import tomllib

from .config import ROOT

PRIVATE_VOICE_CONFIG = ROOT / "data" / "luffy" / "voice.toml"
STT_MODELS = ("base", "whisper-small-pt-br")


def stt_required_files(model: str) -> tuple[str, ...]:
    if model == "base":
        return ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")
    if model == "whisper-small-pt-br":
        return ("model.bin", "config.json", "tokenizer.json", "vocabulary.json",
                "preprocessor_config.json")
    raise ValueError("Modelo STT fora do catálogo local")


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
    stt_initial_prompt: str = ""

    @property
    def stt_path(self) -> Path:
        return self.models_dir / "stt" / self.stt_model

    @property
    def voice_path(self) -> Path:
        return self.models_dir / "tts" / f"{self.tts_voice}.onnx"


def load_audio_settings(path: Path | None = None) -> AudioSettings:
    with (path or ROOT / "config" / "default.toml").open("rb") as file:
        raw = tomllib.load(file)["audio"]
    if path is None and PRIVATE_VOICE_CONFIG.is_file():
        with PRIVATE_VOICE_CONFIG.open("rb") as file:
            override = tomllib.load(file).get("audio", {})
        if set(override) - {"stt_model", "stt_initial_prompt"}:
            raise ValueError("Opção privada de voz desconhecida")
        raw.update(override)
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
    if raw["stt_model"] not in STT_MODELS:
        raise ValueError("Modelo STT fora do catálogo local")
    prompt = raw.get("stt_initial_prompt", "")
    if not isinstance(prompt, str) or len(prompt) > 240 or "\n" in prompt or "\r" in prompt:
        raise ValueError("Vocabulário contextual de STT inválido")
    if raw["stt_model"] == "whisper-small-pt-br" and (raw["stt_device"], raw["stt_compute_type"], raw["stt_language"]) != ("cpu", "int8", "pt"):
        raise ValueError("Whisper Small PT-BR exige CPU, int8 e idioma pt")
    return AudioSettings(raw["input_device"], raw["output_device"], raw["capture_rate"],
                         raw["max_record_seconds"], raw["record_timeout_seconds"], raw["hermes_timeout_seconds"],
                         raw["stt_backend"], raw["stt_model"], raw["stt_language"],
                         raw["stt_device"], raw["stt_compute_type"], raw["tts_backend"],
                         raw["tts_voice"], raw["speech_speed"], models_dir, prompt)


def set_stt_model(model: str) -> None:
    if model not in STT_MODELS:
        raise ValueError("Modelo STT fora do catálogo local")
    settings = load_audio_settings()
    if not all((settings.models_dir / "stt" / model / name).is_file()
               for name in stt_required_files(model)):
        raise RuntimeError("Modelo STT local incompleto")
    target = PRIVATE_VOICE_CONFIG
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f'[audio]\nstt_model = "{model}"\n'
                      f'stt_initial_prompt = {json.dumps(settings.stt_initial_prompt, ensure_ascii=False)}\n',
                      encoding="utf-8")
