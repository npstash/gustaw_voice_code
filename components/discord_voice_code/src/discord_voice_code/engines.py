"""The model engines: transcription, speech and voice activity detection (DESIGN.md, section 5.2).

Each engine is behind a small interface. All models load at start and stay in
memory (SRS.md, REQ-006). The libraries are imported only here.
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
    import openvino_genai as og
    from piper import PiperVoice

from voice_code_common import logs

from . import audio

transcription_log = logs.get("transcription")
feedback_log = logs.get("feedback")
segmenter_log = logs.get("segmenter")

VAD_RATE = 16000
VAD_FRAME = 512          # samples: 32 ms at 16 kHz (DESIGN.md, VAD_FRAME)
VAD_CONTEXT = 64         # samples of the frame before, that Silero needs


class Transcriber(Protocol):
    """Speech to text. WhisperTranscriber implements it; tests give a fake."""

    def load(self) -> None: ...

    def transcribe(self, pcm16k: bytes) -> tuple[str, str | None]: ...


class VoiceSynthesizer(Protocol):
    """Text to speech, one voice for each language. PiperVoices implements it; tests give a fake."""

    def load(self, languages_to_paths: Mapping[str, Path]) -> None: ...

    def languages(self) -> set[str]: ...

    def speak(self, text: str, language: str) -> bytes: ...


class WhisperTranscriber:
    """Whisper through OpenVINO GenAI (DESIGN.md, section 5.2, "Transcription").

    Two models stay loaded. An utterance of up to ``switch_s`` seconds goes to the
    accurate model, a longer one to the fast model (REQ-023). Whisper detects the
    language (REQ-007). The vocabulary prompt goes with each call (REQ-022).
    """

    def __init__(self, accurate_dir: Path, fast_dir: Path, device: str, switch_s: float, prompt: str,
                 cache_dir: Path):
        self.dirs = {"accurate": Path(accurate_dir), "fast": Path(fast_dir)}
        self.device = device
        self.switch_s = switch_s
        self.prompt = prompt
        self.cache_dir = Path(cache_dir)
        self._pipes: dict[str, og.WhisperPipeline] = {}
        self._lock = threading.Lock()

    def load(self) -> None:
        import openvino_genai as og

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        for kind, folder in self.dirs.items():
            started = time.monotonic()
            self._pipes[kind] = og.WhisperPipeline(str(folder), self.device, CACHE_DIR=str(self.cache_dir))
            transcription_log.info("Whisper %s model loaded on %s in %.1f s: %s", kind, self.device,
                                   time.monotonic() - started, folder.name)

    def model_for(self, seconds: float) -> str:
        return "accurate" if seconds <= self.switch_s else "fast"

    def transcribe(self, pcm16k: bytes) -> tuple[str, str | None]:
        """Return the text and the detected language (an ISO 639-1 code, or None)."""
        samples = audio.pcm16_to_float(pcm16k)
        kind = self.model_for(len(samples) / VAD_RATE)
        pipe = self._pipes[kind]
        with self._lock:
            config = pipe.get_generation_config()
            config.task = "transcribe"
            config.language = None
            config.return_timestamps = True
            config.max_new_tokens = 440
            if self.prompt:
                config.initial_prompt = self.prompt
            result = pipe.generate(samples.tolist(), config)
        text = " ".join(t.strip() for t in result.texts).strip()
        language = getattr(result, "language", None)
        language = str(language).strip("<|>") if language else None
        transcription_log.debug("Transcribed with the %s model, language %s", kind, language)
        return text, language


class PiperVoices:
    """Piper voices: one for each language, all in memory (REQ-006)."""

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

    def speak(self, text: str, language: str) -> bytes:
        """Return 48 kHz stereo PCM for the text (one sentence)."""
        with self._lock:
            voice = self._voices[language]
            chunks = list(voice.synthesize(text))
        if not chunks:
            return b""
        rate = chunks[0].sample_rate
        samples = np.concatenate([c.audio_float_array for c in chunks]).astype(np.float32)
        return audio.to_discord(samples, rate)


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
