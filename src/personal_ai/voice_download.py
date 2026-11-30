"""Download explicito e idempotente dos dois recursos de voz aprovados."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4


@dataclass(frozen=True)
class Resource:
    url: str
    destination: Path
    sha256sum: str | None = None


def resources(settings) -> list[Resource]:
    if settings.stt_model != "base" or settings.tts_voice != "pt_BR-faber-medium":
        raise ValueError("voice-download oferece apenas os dois modelos autorizados")
    stt = "https://huggingface.co/Systran/faster-whisper-base/resolve/main/"
    tts = "https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/faber/medium/"
    return [
        Resource(stt + "config.json", settings.stt_path / "config.json"),
        Resource(stt + "tokenizer.json", settings.stt_path / "tokenizer.json"),
        Resource(stt + "vocabulary.txt", settings.stt_path / "vocabulary.txt"),
        Resource(stt + "model.bin", settings.stt_path / "model.bin",
                 "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9"),
        Resource(tts + "pt_BR-faber-medium.onnx.json",
                 settings.voice_path.with_suffix(".onnx.json")),
        Resource(tts + "pt_BR-faber-medium.onnx", settings.voice_path,
                 "75e913eb463db0b6ac7ddf68d3e4c9ac19ace36dc3b710a81039b448352b8ffc"),
    ]


def _digest(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_resources(settings, progress=print) -> None:
    for resource in resources(settings):
        target = resource.destination
        if target.exists():
            if resource.sha256sum and _digest(target) != resource.sha256sum:
                raise RuntimeError(f"Arquivo existente com hash divergente: {target}")
            progress(f"Preservado: {target.name}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f"{target.name}.{uuid4().hex}.part")
        try:
            progress(f"Baixando: {target.name}")
            with urlopen(resource.url, timeout=60) as response, temporary.open("xb") as output:
                for chunk in iter(lambda: response.read(1024 * 1024), b""):
                    output.write(chunk)
            if resource.sha256sum and _digest(temporary) != resource.sha256sum:
                raise RuntimeError(f"SHA-256 divergente: {target.name}")
            if target.suffix == ".json":
                with temporary.open("r", encoding="utf-8") as source:
                    json.load(source)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
