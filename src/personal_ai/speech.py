"""Contratos de STT/TTS e implementacoes locais opcionais."""
from io import BytesIO
import re
from typing import Protocol
import wave

from .audio import AudioClip
from .voice_config import stt_required_files


class Transcriber(Protocol):
    def transcribe(self, clip: AudioClip) -> str: ...


class Synthesizer(Protocol):
    def synthesize(self, text: str) -> AudioClip: ...


def speech_text(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.I | re.S)
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"[`*_#>|]", "", text)
    return " ".join(text.split())[:4000]


class FasterWhisperSTT:
    def __init__(self, settings):
        self.settings = settings
        self._model = None

    def transcribe(self, clip: AudioClip) -> str:
        if clip.empty:
            return ""
        required = stt_required_files(self.settings.stt_model)
        if not all((self.settings.stt_path / name).is_file() for name in required):
            raise RuntimeError("Modelo STT local ausente; execute voice-resources")
        try:
            import numpy as np
            from faster_whisper import WhisperModel
            if self._model is None:
                self._model = WhisperModel(str(self.settings.stt_path),
                                           device=self.settings.stt_device,
                                           compute_type=self.settings.stt_compute_type,
                                           local_files_only=True)
            samples = np.frombuffer(clip.pcm16, dtype="<i2").astype(np.float32) / 32768.0
            if clip.sample_rate != 16000:
                count = round(len(samples) * 16000 / clip.sample_rate)
                samples = np.interp(np.arange(count) * clip.sample_rate / 16000,
                                    np.arange(len(samples)), samples).astype(np.float32)
            options = {"language": self.settings.stt_language, "vad_filter": True}
            if self.settings.stt_model == "whisper-small-pt-br" and self.settings.stt_initial_prompt:
                options["initial_prompt"] = self.settings.stt_initial_prompt
            segments, _ = self._model.transcribe(samples, **options)
            return " ".join(segment.text.strip() for segment in segments).strip()
        except (ImportError, OSError) as exc:
            raise RuntimeError("Faster-Whisper indisponivel neste Python") from exc


class PiperTTS:
    def __init__(self, settings):
        self.settings = settings
        self._voice = None

    def synthesize(self, text: str) -> AudioClip:
        text = speech_text(text)
        if not text:
            return AudioClip(b"", 22050)
        path = self.settings.voice_path
        if not path.is_file() or not path.with_suffix(path.suffix + ".json").is_file():
            raise RuntimeError("Voz Piper local ausente; execute voice-resources")
        try:
            from piper import PiperVoice, SynthesisConfig
            if self._voice is None:
                self._voice = PiperVoice.load(str(path), use_cuda=False)
            out = BytesIO()
            with wave.open(out, "wb") as wav_file:
                self._voice.synthesize_wav(text, wav_file,
                    syn_config=SynthesisConfig(length_scale=1 / self.settings.speech_speed))
            out.seek(0)
            with wave.open(out, "rb") as wav_file:
                if wav_file.getsampwidth() != 2:
                    raise RuntimeError("Piper retornou audio sem PCM16")
                return AudioClip(wav_file.readframes(wav_file.getnframes()),
                                 wav_file.getframerate(), wav_file.getnchannels())
        except (ImportError, OSError) as exc:
            raise RuntimeError("Piper indisponivel neste Python") from exc
