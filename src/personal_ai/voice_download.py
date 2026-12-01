"""Download explicito e idempotente dos dois recursos de voz aprovados."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import shutil
from urllib.request import urlopen
from uuid import uuid4


@dataclass(frozen=True)
class Resource:
    url: str
    destination: Path
    sha256sum: str | None = None
    size: int | None = None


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


SMALL_PTBR_REVISION = "d2e41f57b396da0d6987c6186f0dccef1dba0f71"
SMALL_PTBR_FILES = (
    ("config.json", 2348, "707bcfea9f540464f702957e4c974a262cd378df563f25c96da0778e3b9f7b84"),
    ("preprocessor_config.json", 356, "994838f1fa6462c8b9b3c90edada831f11f3dd8b4664634e18f4694d005c9dbf"),
    ("vocabulary.json", 1068103, "5ad28279db5e546349708b9a74736e2c018737ac5a600f1048f1f26c99b85b47"),
    ("model.bin", 248203797, "a1012131e6254f68ce847ce6362e03a86b6e98148f5504e75fdaf4b92813d1d1"),
)


def small_ptbr_resources(settings) -> list[Resource]:
    if settings.stt_model != "whisper-small-pt-br":
        raise ValueError("Selecione whisper-small-pt-br para este download")
    base = ("https://huggingface.co/EtMmohammedHafsati/"
            f"pt__RodrigoFardin__whisper-small-pt-br__int8/resolve/{SMALL_PTBR_REVISION}/")
    return [Resource(base + name, settings.stt_path / name, digest, size)
            for name, size, digest in SMALL_PTBR_FILES]


def _download_files(items: list[Resource], progress) -> None:
    for resource in items:
        target = resource.destination
        if target.exists():
            if resource.size is not None and target.stat().st_size != resource.size:
                raise RuntimeError(f"Arquivo existente com tamanho divergente: {target}")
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
            if resource.size is not None and temporary.stat().st_size != resource.size:
                raise RuntimeError(f"Tamanho divergente: {target.name}")
            if resource.sha256sum and _digest(temporary) != resource.sha256sum:
                raise RuntimeError(f"SHA-256 divergente: {target.name}")
            if target.suffix == ".json":
                with temporary.open("r", encoding="utf-8") as source:
                    json.load(source)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def download_resources(settings, progress=print) -> None:
    _download_files(resources(settings), progress)


def download_small_ptbr(settings, progress=print) -> None:
    """Baixa só os arquivos CT2 fixados; reaproveita tokenizer local compatível."""
    items = small_ptbr_resources(settings)
    target = settings.stt_path
    required = sum(size for _, size, _ in SMALL_PTBR_FILES) + 3_000_000
    if shutil.disk_usage(settings.models_dir).free < required * 2:
        raise RuntimeError("Espaço livre insuficiente para baixar o modelo com margem de segurança")
    base_tokenizer = settings.models_dir / "stt" / "base" / "tokenizer.json"
    if not base_tokenizer.is_file():
        raise RuntimeError("Tokenizer do Whisper Base local ausente")
    from tokenizers import Tokenizer
    import json

    # O export CT2 não publicou tokenizer.json. Os IDs comuns precisam coincidir
    # antes de copiar o tokenizer multilingue já instalado, sem acesso remoto em uso.
    vocab_resource = next(item for item in items if item.destination.name == "vocabulary.json")
    _download_files([vocab_resource], progress)
    vocab = json.loads(vocab_resource.destination.read_text(encoding="utf-8"))
    token_data = json.loads(base_tokenizer.read_text(encoding="utf-8"))
    ids = dict(token_data["model"]["vocab"])
    ids.update({item["content"]: item["id"] for item in token_data["added_tokens"]})
    if any(ids.get(token) != index for index, token in enumerate(vocab[:50364])):
        raise RuntimeError("Tokenizer local incompatível com a conversão")
    if len(vocab) != 51865 or not vocab[50364].startswith("<|0.00|>"):
        raise RuntimeError("Vocabulário CT2 inesperado")
    tokenizer_target = target / "tokenizer.json"
    if not tokenizer_target.exists():
        tokenizer_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(base_tokenizer, tokenizer_target)
    if _digest(tokenizer_target) != _digest(base_tokenizer):
        raise RuntimeError("Tokenizer copiado diverge do Whisper Base")
    Tokenizer.from_file(str(tokenizer_target))
    _download_files([item for item in items if item != vocab_resource], progress)
