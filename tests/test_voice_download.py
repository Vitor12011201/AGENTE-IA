import unittest
from hashlib import sha256
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from personal_ai.config import ROOT
from personal_ai.voice_download import Resource, download_resources


class DownloadTests(unittest.TestCase):
    def test_download_is_idempotent_and_removes_only_its_partial_file(self):
        base = ROOT / "data" / "test-fixtures" / "voice-download"
        suffix = uuid4().hex
        good = base / f"good-{suffix}.bin"
        bad = base / f"bad-{suffix}.bin"
        resource = Resource("https://huggingface.co/example/good", good, sha256(b"ok").hexdigest())
        settings = object()
        with patch("personal_ai.voice_download.resources", return_value=[resource]), \
             patch("personal_ai.voice_download.urlopen", return_value=BytesIO(b"ok")) as fetch:
            download_resources(settings, lambda _: None)
            download_resources(settings, lambda _: None)
        self.assertEqual(good.read_bytes(), b"ok")
        self.assertEqual(fetch.call_count, 1)

        wrong_hash = Resource("https://huggingface.co/example/bad", bad, sha256(b"expected").hexdigest())
        with patch("personal_ai.voice_download.resources", return_value=[wrong_hash]), \
             patch("personal_ai.voice_download.urlopen", return_value=BytesIO(b"wrong")):
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                download_resources(settings, lambda _: None)
        self.assertFalse(bad.exists())
        self.assertEqual(list(base.glob(f"{bad.name}.*.part")), [])
        good.unlink()
