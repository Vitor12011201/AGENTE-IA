"""Comparação local de STT. Nunca inicia Hermes, habilidades ou microfone."""
import argparse
import ctypes
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata
import wave

from personal_ai.audio import AudioClip
from personal_ai.speech import FasterWhisperSTT
from personal_ai.voice_config import load_audio_settings


def words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return re.findall(r"[a-z0-9]+", plain)


def wer(reference: str, hypothesis: str) -> float | None:
    expected, actual = words(reference), words(hypothesis)
    if not expected:
        return None
    previous = list(range(len(actual) + 1))
    for index, token in enumerate(expected, 1):
        current = [index]
        for offset, other in enumerate(actual, 1):
            current.append(min(current[-1] + 1, previous[offset] + 1,
                               previous[offset - 1] + (token != other)))
        previous = current
    return previous[-1] / len(expected)


def working_set() -> tuple[int, int]:
    """RAM atual e pico do processo; ambos incluem o modelo carregado."""
    if sys.platform != "win32":
        return 0, 0

    class MemoryCounters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

    counters = MemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    get_process = ctypes.windll.kernel32.GetCurrentProcess
    get_process.restype = ctypes.c_void_p
    memory_info = ctypes.windll.psapi.GetProcessMemoryInfo
    memory_info.argtypes = (ctypes.c_void_p, ctypes.POINTER(MemoryCounters), ctypes.c_ulong)
    memory_info.restype = ctypes.c_int
    if not memory_info(get_process(), ctypes.byref(counters), counters.cb):
        raise OSError("Falha ao consultar RAM do processo")
    return counters.WorkingSetSize, counters.PeakWorkingSetSize


def read_clip(path: Path) -> AudioClip:
    with wave.open(str(path), "rb") as source:
        if source.getnchannels() != 1 or source.getsampwidth() != 2 or \
                source.getcomptype() != "NONE":
            raise ValueError("Cada WAV deve ser PCM16 mono")
        if source.getframerate() != 16000:
            raise ValueError("Cada WAV deve ter 16 kHz")
        return AudioClip(source.readframes(source.getnframes()), 16000)


def worker(payload: dict) -> None:
    from dataclasses import replace

    settings = replace(load_audio_settings(), stt_model=payload["model"],
                       stt_initial_prompt=payload["prompt"])
    stt = FasterWhisperSTT(settings)
    started = time.perf_counter()
    cpu_started = time.process_time()
    # O carregamento é medido com áudio vazio? Não: transcribe não carrega nesse caso.
    import faster_whisper
    stt._model = faster_whisper.WhisperModel(str(settings.stt_path), device="cpu",
                                             compute_type="int8", local_files_only=True)
    load_seconds = time.perf_counter() - started
    load_cpu = time.process_time() - cpu_started
    ram_loaded, _ = working_set()
    rows = []
    for item in payload["cases"]:
        clip = read_clip(Path(item["audio"]))
        started = time.perf_counter()
        cpu_started = time.process_time()
        transcript = stt.transcribe(clip)
        seconds = time.perf_counter() - started
        cpu = time.process_time() - cpu_started
        ram, peak = working_set()
        rows.append({"id": item["id"], "text": transcript, "seconds": seconds,
                     "cpu_seconds": cpu, "ram_bytes": ram, "peak_bytes": peak})
    print(json.dumps({"load_seconds": load_seconds, "load_cpu_seconds": load_cpu,
                      "ram_loaded_bytes": ram_loaded, "rows": rows}, ensure_ascii=False))


def run_profile(model: str, prompt: str, cases: list[dict]) -> dict:
    completed = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker"],
                               input=json.dumps({"model": model, "prompt": prompt,
                                                 "cases": cases}, ensure_ascii=False),
                               text=True, capture_output=True, check=True)
    return json.loads(completed.stdout)


def main() -> None:
    parser = argparse.ArgumentParser(description="Compara STT local nos mesmos WAVs")
    parser.add_argument("manifest", nargs="?", type=Path)
    parser.add_argument("--show-text", action="store_true",
                        help="Mostrar referências e transcrições somente neste terminal")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(json.load(sys.stdin))
        return
    if args.manifest is None:
        parser.error("informe o manifesto JSON local")
    cases = json.loads(args.manifest.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases or any(
            not isinstance(row, dict) or not all(key in row for key in ("id", "audio", "reference"))
            for row in cases):
        parser.error("manifesto deve ser lista de id, audio e reference")
    for row in cases:
        if not Path(row["audio"]).is_file():
            parser.error(f"WAV ausente para {row['id']}")
    prompt = load_audio_settings().stt_initial_prompt
    profiles = [("base", "base", ""), ("small", "whisper-small-pt-br", "")]
    if prompt:
        profiles.append(("small_prompt", "whisper-small-pt-br", prompt))
    print("Execução local; nenhum assistente, habilidade ou serviço externo é chamado.")
    for label, model, context in profiles:
        result = run_profile(model, context, cases)
        total_words = total_errors = 0
        entity_hits = entity_total = negation_hits = negation_total = 0
        hallucinations = 0
        for case, row in zip(cases, result["rows"], strict=True):
            expected, actual = words(case["reference"]), words(row["text"])
            score = wer(case["reference"], row["text"])
            if score is not None:
                total_words += len(expected)
                total_errors += round(score * len(expected))
            entities = case.get("entities", [])
            hits = sum(" ".join(words(entity)) in " ".join(actual) for entity in entities)
            entity_hits += hits
            entity_total += len(entities)
            negations = [token for token in expected if token in {"nao", "nunca", "sem", "jamais"}]
            negation_hits += sum(actual.count(token) >= negations.count(token)
                                 for token in set(negations))
            negation_total += len(set(negations))
            if not expected and actual:
                hallucinations += 1
            print(f"{label} {case['id']}: WER={'n/a' if score is None else f'{score:.1%}'} "
                  f"entidades={hits}/{len(entities)} negações="
                  f"{sum(actual.count(token) >= negations.count(token) for token in set(negations))}/"
                  f"{len(set(negations))} tempo={row['seconds']:.2f}s "
                  f"CPU={row['cpu_seconds']:.2f}s RAM={row['ram_bytes']/2**20:.0f}MiB "
                  f"pico={row['peak_bytes']/2**20:.0f}MiB "
                  f"silêncio/ruído_com_texto={bool(not expected and actual)}")
            if args.show_text:
                print(f"  referência: {case['reference']}\n  transcrição: {row['text']}")
        print(f"{label} total: WER={'n/a' if not total_words else f'{total_errors/total_words:.1%}'} "
              f"entidades={entity_hits}/{entity_total} negações={negation_hits}/{negation_total} "
              f"alucinações_em_referência_vazia={hallucinations} "
              f"carga={result['load_seconds']:.2f}s CPU_carga={result['load_cpu_seconds']:.2f}s "
              f"RAM_carregada={result['ram_loaded_bytes']/2**20:.0f}MiB")
    print("Revise manualmente intenção, nomes e palavras omitidas; WER não mede significado.")


if __name__ == "__main__":
    main()
