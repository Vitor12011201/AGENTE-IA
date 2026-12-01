import unittest
from unittest.mock import patch

from personal_ai.hermes import HermesClient
from personal_ai.http import LocalAPIError


class HermesTests(unittest.TestCase):
    def setUp(self):
        self.client = HermesClient("http://127.0.0.1:8765/v1", "secret")

    def test_sends_message_to_hermes_api(self):
        result = {"choices": [{"finish_reason": "stop", "message": {"content": "Ola!"}}]}
        with patch("personal_ai.hermes.json_request", return_value=result) as request:
            self.assertEqual(self.client.ask("Oi", "google/gemma-4-e2b"), "Ola!")
        self.assertEqual(request.call_args.kwargs["payload"]["model"], "google/gemma-4-e2b")
        self.assertEqual(request.call_args.kwargs["key"], "secret")

    def test_explicit_local_provider_selects_requested_model(self):
        client = HermesClient("http://127.0.0.1:8765/v1", "synthetic", provider="lmstudio")
        result = {"choices": [{"finish_reason": "stop", "message": {"content": "OK"}}]}
        with patch("personal_ai.hermes.json_request", return_value=result) as request:
            self.assertEqual(client.ask("Responda OK", "qwen/qwen3-4b-2507"), "OK")
        self.assertEqual(request.call_args.kwargs["payload"]["model"], "qwen/qwen3-4b-2507")
        self.assertEqual(request.call_args.kwargs["payload"]["provider"], "lmstudio")

    def test_rejects_failed_turn(self):
        result = {"choices": [{"finish_reason": "error", "message": {"content": ""}}]}
        with patch("personal_ai.hermes.json_request", return_value=result):
            with self.assertRaises(LocalAPIError):
                self.client.ask("Oi")

    def test_session_header_is_explicit(self):
        result = {"choices": [{"finish_reason": "stop", "message": {"content": "Oi"}}]}
        with patch("personal_ai.hermes.json_request", return_value=result) as request:
            self.client.ask("Oi", session_id="voice-session-1")
        self.assertEqual(request.call_args.kwargs["extra_headers"],
                         {"X-Hermes-Session-Id": "voice-session-1"})

    def test_system_identity_is_sent_separately_from_user_request(self):
        result = {"choices": [{"finish_reason": "stop", "message": {"content": "Sou Luffy"}}]}
        with patch("personal_ai.hermes.json_request", return_value=result) as request:
            self.client.ask("Quem e voce?", system_prompt="Voce e Luffy")
        self.assertEqual(request.call_args.kwargs["payload"]["messages"], [
            {"role": "system", "content": "Voce e Luffy"},
            {"role": "user", "content": "Quem e voce?"}])
