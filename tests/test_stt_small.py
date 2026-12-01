"""Contratos locais do STT PT-BR, sem áudio real ou rede."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

from personal_ai.audio import AudioClip
from personal_ai.speech import FasterWhisperSTT
from personal_ai.voice_config import load_audio_settings, stt_required_files
from personal_ai.voice_download import SMALL_PTBR_FILES, SMALL_PTBR_REVISION


class SmallSTTTests(unittest.TestCase):
    def test_private_selection_and_context_are_validated(self):
        with TemporaryDirectory() as folder:
            private = Path(folder) / "voice.toml"
            private.write_text('[audio]\nstt_model = "whisper-small-pt-br"\n'
                               'stt_initial_prompt = "Vocabulário possível: Luffy."\n', encoding="utf-8")
            with patch("personal_ai.voice_config.PRIVATE_VOICE_CONFIG", private):
                settings = load_audio_settings()
                self.assertEqual((settings.stt_model, settings.stt_device,
                                  settings.stt_compute_type, settings.stt_language),
                                 ("whisper-small-pt-br", "cpu", "int8", "pt"))
                self.assertIn("vocabulary.json", stt_required_files(settings.stt_model))
                private.write_text('[audio]\nstt_model = "outro"\n', encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_audio_settings()

    def test_local_loader_passes_optional_prompt_only_to_small(self):
        with TemporaryDirectory() as folder:
            model_path = Path(folder)
            for name in stt_required_files("whisper-small-pt-br"):
                (model_path / name).touch()
            model = Mock(transcribe=Mock(return_value=([SimpleNamespace(text=" Luffy ")], None)))
            fake = SimpleNamespace(WhisperModel=Mock(return_value=model))
            settings = SimpleNamespace(stt_model="whisper-small-pt-br", stt_path=model_path,
                                       stt_device="cpu", stt_compute_type="int8",
                                       stt_language="pt", stt_initial_prompt="Luffy")
            with patch.dict(sys.modules, {"faster_whisper": fake}):
                result = FasterWhisperSTT(settings).transcribe(AudioClip(b"\1\0" * 100, 16000))
            self.assertEqual(result, "Luffy")
            self.assertTrue(fake.WhisperModel.call_args.kwargs["local_files_only"])
            self.assertEqual(model.transcribe.call_args.kwargs["initial_prompt"], "Luffy")

    def test_download_manifest_pins_revision_size_and_hash(self):
        self.assertEqual(len(SMALL_PTBR_REVISION), 40)
        self.assertEqual({name for name, _, _ in SMALL_PTBR_FILES},
                         {"model.bin", "config.json", "preprocessor_config.json",
                          "vocabulary.json"})
        self.assertTrue(all(size > 0 and len(digest) == 64
                            for _, size, digest in SMALL_PTBR_FILES))


if __name__ == "__main__":
    unittest.main()
