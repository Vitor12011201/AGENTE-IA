import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from personal_ai.audio import AudioClip, SoundDeviceRecorder, SoundDevicePlayer
from personal_ai.speech import FasterWhisperSTT, PiperTTS, speech_text
from personal_ai.voice import State, VoiceConversation


class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.clip = AudioClip(b"\x01\x00" * 100, 16000)
        self.recorder = Mock(record_until=Mock(return_value=self.clip))
        self.stt = Mock(transcribe=Mock(return_value="Bom dia"))
        self.hermes = Mock(ask=Mock(return_value="Olá!"))
        self.tts = Mock(synthesize=Mock(return_value=self.clip))
        self.player = Mock(play=Mock())
        self.states = []
        self.session = VoiceConversation(self.recorder, self.stt, self.hermes,
                                         self.tts, self.player, "modelo-local", self.states.append)

    def test_full_flow_reuses_session_without_echo_capture(self):
        self.assertEqual(self.session.turn(lambda: None), ("Bom dia", "Olá!"))
        self.assertEqual(self.session.turn(lambda: None), ("Bom dia", "Olá!"))
        ids = [call.kwargs["session_id"] for call in self.hermes.ask.call_args_list]
        self.assertEqual(ids, [self.session.session_id] * 2)
        self.assertEqual(self.states[:5], [State.LISTENING, State.TRANSCRIBING,
                                          State.THINKING, State.SPEAKING, State.IDLE])
        self.assertEqual(self.recorder.record_until.call_count, 2)
        self.assertEqual(self.player.play.call_count, 2)

    def test_empty_transcription_stops_before_hermes(self):
        self.stt.transcribe.return_value = "  "
        self.assertEqual(self.session.turn(lambda: None), ("", ""))
        self.hermes.ask.assert_not_called()
        self.tts.synthesize.assert_not_called()
        self.assertEqual(self.session.state, State.IDLE)

    def test_microphone_stt_hermes_tts_and_player_failures(self):
        for component, method in ((self.recorder, "record_until"), (self.stt, "transcribe"),
                                  (self.hermes, "ask"), (self.tts, "synthesize"),
                                  (self.player, "play")):
            with self.subTest(method=method):
                getattr(component, method).side_effect = RuntimeError(method)
                with self.assertRaisesRegex(RuntimeError, method):
                    self.session.turn(lambda: None)
                self.assertEqual(self.session.state, State.ERROR)
                getattr(component, method).side_effect = None
                self.session.state = State.IDLE

    def test_cancelled_capture_never_calls_hermes(self):
        self.recorder.record_until.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.session.turn(lambda: None)
        self.hermes.ask.assert_not_called()
        self.assertEqual(self.session.state, State.ERROR)

    def test_markdown_and_reasoning_removed(self):
        self.assertEqual(speech_text("<think>segredo</think> **Olá** [site](https://a) ```python\nx\n```"),
                         "Olá site")

    def test_stt_empty_clip_does_not_load_model(self):
        settings = Mock()
        with patch.dict("sys.modules", {"faster_whisper": None}):
            self.assertEqual(FasterWhisperSTT(settings).transcribe(AudioClip(b"", 16000)), "")

    def test_piper_requires_local_voice_and_never_creates_wav_file(self):
        settings = Mock()
        settings.voice_path.is_file.return_value = False
        with self.assertRaisesRegex(RuntimeError, "Voz Piper"):
            PiperTTS(settings).synthesize("Olá")

    def test_piper_synthesizes_in_memory_and_reuses_voice(self):
        fake_voice = Mock()
        def write_wav(text, output, syn_config):
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(22050)
            output.writeframes(b"\x01\x00" * 3)
        fake_voice.synthesize_wav.side_effect = write_wav
        fake_module = SimpleNamespace(PiperVoice=SimpleNamespace(load=Mock(return_value=fake_voice)),
                                      SynthesisConfig=lambda **kwargs: kwargs)
        settings = Mock(voice_path=Path("data/voice-models/tts/voice.onnx"), speech_speed=1.0)
        with patch.object(Path, "is_file", return_value=True), patch.dict("sys.modules", {"piper": fake_module}):
            tts = PiperTTS(settings)
            clip1 = tts.synthesize("**Olá**")
            clip2 = tts.synthesize("Bom dia")
        self.assertEqual(clip1.sample_rate, 22050)
        self.assertEqual(clip1.pcm16, b"\x01\x00" * 3)
        self.assertEqual(clip2.pcm16, clip1.pcm16)
        self.assertEqual(fake_module.PiperVoice.load.call_count, 1)
        self.assertEqual(fake_voice.synthesize_wav.call_args_list[0].args[0], "Olá")

    def test_capture_and_playback_use_separate_streams(self):
        settings = Mock(input_device=-1, output_device=-1, capture_rate=16000,
                        max_record_seconds=1, record_timeout_seconds=1)
        stream = MagicMock()
        stream.__enter__.return_value = stream
        sd = Mock(RawInputStream=Mock(return_value=stream),
                  RawOutputStream=Mock(return_value=stream))
        with patch("personal_ai.audio._sounddevice", return_value=sd):
            SoundDeviceRecorder(settings).record_until(lambda: None)
            SoundDevicePlayer(settings).play(self.clip)
        self.assertEqual(sd.RawInputStream.call_count, 1)
        self.assertEqual(sd.RawOutputStream.call_count, 1)
        stream.stop.assert_called()
        stream.write.assert_called_once_with(self.clip.pcm16)
