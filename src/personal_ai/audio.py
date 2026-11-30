"""Captura e reproducao locais; nenhuma gravacao e salva em disco."""
from dataclasses import dataclass
import threading


@dataclass(frozen=True)
class AudioClip:
    pcm16: bytes
    sample_rate: int
    channels: int = 1

    @property
    def empty(self) -> bool:
        return len(self.pcm16) == 0 or not any(self.pcm16)


def _sounddevice():
    try:
        import sounddevice as sd
        return sd
    except (ImportError, OSError) as exc:
        raise RuntimeError("sounddevice indisponivel; instale o extra voice em ambiente virtual") from exc


def list_devices() -> list[str]:
    sd = _sounddevice()
    return [f"{index}: {device['name']} (entrada {device['max_input_channels']}, saida {device['max_output_channels']})"
            for index, device in enumerate(sd.query_devices())]


class SoundDeviceRecorder:
    def __init__(self, settings):
        self.settings = settings

    def record_until(self, stop):
        sd = _sounddevice()
        device = None if self.settings.input_device < 0 else self.settings.input_device
        try:
            sd.check_input_settings(device=device, channels=1, samplerate=self.settings.capture_rate, dtype="int16")
            rate = self.settings.capture_rate
        except Exception:
            try:
                rate = int(sd.query_devices(device, "input")["default_samplerate"])
                sd.check_input_settings(device=device, channels=1, samplerate=rate, dtype="int16")
            except Exception as exc:
                raise RuntimeError("Microfone indisponivel ou sem permissao") from exc
        chunks = []
        limit = int(rate * self.settings.max_record_seconds * 2)
        size = 0
        def callback(indata, frames, time_info, status):
            nonlocal size
            if size < limit:
                data = bytes(indata)[:limit-size]
                chunks.append(data)
                size += len(data)
        try:
            with sd.RawInputStream(samplerate=rate, channels=1, dtype="int16", device=device,
                                   callback=callback) as stream:
                timer = threading.Timer(self.settings.record_timeout_seconds, stream.stop)
                timer.start()
                try:
                    stop()
                finally:
                    timer.cancel()
                    stream.stop()
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            raise RuntimeError("Falha na captura do microfone") from exc
        return AudioClip(b"".join(chunks), rate)


class SoundDevicePlayer:
    def __init__(self, settings):
        self.settings = settings

    def play(self, clip: AudioClip):
        sd = _sounddevice()
        device = None if self.settings.output_device < 0 else self.settings.output_device
        try:
            with sd.RawOutputStream(samplerate=clip.sample_rate, channels=clip.channels,
                                    dtype="int16", device=device) as stream:
                stream.write(clip.pcm16)
        except Exception as exc:
            raise RuntimeError("Falha na reproducao do audio") from exc
