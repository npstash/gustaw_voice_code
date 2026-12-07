"""The model engines: speech and voice activity detection.

Each engine is behind a small interface. All models load at start and stay in
memory. The libraries are imported only here.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import numpy as np

if TYPE_CHECKING:   # the libraries load when an engine loads
    import onnxruntime as ort
    from piper import PiperVoice

from gustaw_voice_code_voice_client import logs

from .pcm import Pcm, from_float

feedback_log = logs.get("feedback")
segmenter_log = logs.get("segmenter")

VAD_RATE = 16000
VAD_FRAME = 512          # samples: 32 ms at 16 kHz
VAD_CONTEXT = 64         # samples of the frame before, that Silero needs


class VoiceSynthesizer(Protocol):
    """Text to speech, one voice for each language. PiperVoices implements it; tests give a fake."""

    def load(self, languages_to_paths: Mapping[str, Path]) -> None: ...

    def languages(self) -> set[str]: ...

    def speak(self, text: str, language: str) -> Pcm: ...


class PiperVoices:
    """Piper voices: one for each language, all in memory."""

    def __init__(self) -> None:
        self._voices: dict[str, PiperVoice] = {}
        self._lock = threading.Lock()

    def load(self, languages_to_paths: Mapping[str, Path]) -> None:
        from piper import PiperVoice

        for language, path in languages_to_paths.items():
            self._voices[language] = PiperVoice.load(str(path))
            feedback_log.info("Voice loaded: %s (%s)", path.name, language)

    def languages(self) -> set[str]:
        return set(self._voices)

    def speak(self, text: str, language: str) -> Pcm:
        """Return mono PCM at the rate of the voice for the text (one sentence)."""
        with self._lock:
            voice = self._voices[language]
            chunks = list(voice.synthesize(text))
        if not chunks:
            return Pcm(b"", 16000)
        rate = chunks[0].sample_rate
        samples = np.concatenate([c.audio_float_array for c in chunks]).astype(np.float32)
        return from_float(samples, rate)


class SileroVad:
    """Silero VAD (ONNX) on the CPU. One model; ``stream()`` gives one state for each speaker."""

    def __init__(self, model_path: Path, threshold: float):
        self.model_path = Path(model_path)
        self.threshold = threshold
        self._session: ort.InferenceSession | None = None
        self._lock = threading.Lock()

    def load(self) -> None:
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(str(self.model_path), options, providers=["CPUExecutionProvider"])
        segmenter_log.info("Voice activity detection loaded: %s", self.model_path.name)

    def stream(self) -> "VadStream":
        return VadStream(self)

    def run(self, frame: np.ndarray, state: np.ndarray) -> tuple[float, np.ndarray]:
        session = self._session
        if session is None:
            raise RuntimeError("the voice activity model is not loaded")
        with self._lock:
            out, state = session.run(None, {"input": frame, "state": state,
                                                   "sr": np.array(VAD_RATE, np.int64)})
        return float(out[0][0]), state


class VadStream:
    """The state of the voice activity detection for one speaker."""

    def __init__(self, vad: SileroVad):
        self.vad = vad
        self.reset()

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), np.float32)
        self._context = np.zeros((1, VAD_CONTEXT), np.float32)

    def probability(self, frame_pcm16: bytes) -> float:
        samples = np.frombuffer(frame_pcm16, dtype=np.int16).astype(np.float32)[None, :] / 32768.0
        x = np.concatenate([self._context, samples], axis=1)
        prob, self._state = self.vad.run(x, self._state)
        self._context = x[:, -VAD_CONTEXT:]
        return prob

    def is_speech(self, frame_pcm16: bytes) -> bool:
        return self.probability(frame_pcm16) >= self.vad.threshold
