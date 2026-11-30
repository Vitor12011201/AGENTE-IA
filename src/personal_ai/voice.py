"""Fluxo de voz com estados explicitos e sessao Hermes estavel."""
from enum import Enum
import uuid


class State(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    TRANSCRIBING = "TRANSCRIBING"
    THINKING = "THINKING"
    EXECUTING = "EXECUTING"
    SPEAKING = "SPEAKING"
    ERROR = "ERROR"


class VoiceConversation:
    def __init__(self, recorder, transcriber, hermes, synthesizer, player, model,
                 on_state=None, on_transcript=None, on_answer=None, hermes_timeout=180):
        self.recorder = recorder
        self.transcriber = transcriber
        self.hermes = hermes
        self.synthesizer = synthesizer
        self.player = player
        self.model = model
        self.session_id = f"personal-ai-voice-{uuid.uuid4().hex}"
        self.state = State.IDLE
        self.on_state = on_state or (lambda state: None)
        self.on_transcript = on_transcript or (lambda text: None)
        self.on_answer = on_answer or (lambda text: None)
        self.hermes_timeout = hermes_timeout

    def _set(self, state):
        self.state = state
        self.on_state(state)

    def turn(self, stop):
        if self.state not in (State.IDLE, State.ERROR):
            raise RuntimeError("Conversa ja ocupada")
        try:
            self._set(State.LISTENING)
            clip = self.recorder.record_until(stop)
            self._set(State.TRANSCRIBING)
            transcript = self.transcriber.transcribe(clip).strip()
            if not transcript:
                self._set(State.IDLE)
                return "", ""
            self.on_transcript(transcript)
            self._set(State.THINKING)
            answer = self.hermes.ask(transcript, self.model, session_id=self.session_id,
                                     timeout=self.hermes_timeout)
            self.on_answer(answer)
            self._set(State.SPEAKING)
            speech = self.synthesizer.synthesize(answer)
            if not speech.empty:
                self.player.play(speech)
            self._set(State.IDLE)
            return transcript, answer
        except BaseException:
            self._set(State.ERROR)
            raise
