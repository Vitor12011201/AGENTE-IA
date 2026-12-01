"""Diagnostico sem abrir microfone ou reproduzir som."""
from importlib.util import find_spec
from importlib import import_module
import platform

from .audio import _sounddevice, list_devices
from .voice_config import stt_required_files


def voice_resources(settings) -> list[str]:
    return [
        f"STT: {settings.stt_path} ({'pronto' if all((settings.stt_path / name).is_file() for name in stt_required_files(settings.stt_model)) else 'ausente'})",
        f"TTS: {settings.voice_path} ({'pronto' if settings.voice_path.is_file() and settings.voice_path.with_suffix('.onnx.json').is_file() else 'ausente'})",
        "STT base multilingue: Systran/faster-whisper-base, licenca MIT, cerca de 148 MB; copie config.json, model.bin, tokenizer.json e vocabulary.txt para data/voice-models/stt/base.",
        "Origem STT: https://huggingface.co/Systran/faster-whisper-base/tree/main",
        "STT Small PT-BR INT8: conversão de EtMmohammedHafsati, Apache-2.0, 249,3 MB; "
        "baixe com 'personal-ai voice-model download-small-pt-br'.",
        "Origem da conversão: https://huggingface.co/EtMmohammedHafsati/pt__RodrigoFardin__whisper-small-pt-br__int8",
        "TTS pt_BR-faber-medium: rhasspy/piper-voices, dataset CC0, cerca de 63.3 MB; copie .onnx e .onnx.json para data/voice-models/tts/.",
        "Origem TTS: https://huggingface.co/rhasspy/piper-voices/tree/main/pt/pt_BR/faber/medium",
        "Nenhum download é feito por este comando.",
    ]


def voice_doctor(settings, hermes_ok: bool) -> list[str]:
    lines = [f"Python: {platform.python_version()} ({platform.system()})"]
    for name in ("sounddevice", "numpy", "faster_whisper", "piper", "ctranslate2", "onnxruntime"):
        if not find_spec(name):
            lines.append(f"{name}: ausente")
            continue
        try:
            module = import_module(name)
            lines.append(f"{name}: importado ({getattr(module, '__version__', 'versao nao informada')})")
        except Exception as exc:
            lines.append(f"{name}: incompatibilidade ao importar ({type(exc).__name__}: {exc})")
    lines.extend(voice_resources(settings)[:2])
    lines.append(f"Hermes: {'acessivel' if hermes_ok else 'indisponivel'}")
    if not find_spec("sounddevice"):
        lines.append("Dispositivos: nao verificaveis sem sounddevice")
        return lines
    try:
        sd = _sounddevice()
        inputs = sd.query_devices(settings.input_device if settings.input_device >= 0 else None, "input")
        outputs = sd.query_devices(settings.output_device if settings.output_device >= 0 else None, "output")
        lines.extend((f"Entrada: {inputs['name']}", f"Saida: {outputs['name']}"))
    except Exception as exc:
        lines.append(f"Dispositivos indisponiveis: {exc}")
    return lines
