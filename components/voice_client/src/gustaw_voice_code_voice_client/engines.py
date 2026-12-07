"""The model engines: speech and voice activity detection.

Each engine is behind a small interface. All models load at start and stay in
memory. The libraries are imported only here.
"""
from __future__ import annotations

import re
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import numpy as np

if TYPE_CHECKING:   # the libraries load when an engine loads
    import onnxruntime as ort
    from piper import PiperVoice

from gustaw_voice_code_voice_client import logs

from .multilingual import Span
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

    def speak_spans(self, spans: Sequence[Span], language: str, method: str) -> Pcm:
        """Speak one sentence of the language ``language`` with parts in other languages (REQ-154).

        ``split``: each span with the voice of its language. ``phonemes``: the voice of the sentence,
        each span with the pronunciation rules of its language. Other methods: the voice of the sentence only.
        """
        ...


_WORD_CHAR = re.compile(r"\w")
_PHONEME_END = ".,;:!?¡¿…"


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
            samples, rate = self._synthesize(text, language)
        return from_float(samples, rate)

    def speak_spans(self, spans: Sequence[Span], language: str, method: str) -> Pcm:
        with self._lock:
            if method == "split":
                samples, rate = self._split(spans, language)
            elif method == "phonemes":
                samples, rate = self._synthesize(self._phoneme_text(spans, language), language)
            else:
                samples, rate = self._synthesize("".join(s.text for s in spans), language)
        return from_float(samples, rate)

    def _synthesize(self, text: str, language: str) -> tuple[np.ndarray, int]:
        """Float samples and the rate. Call it with the lock."""
        voice = self._voices[language]
        chunks = list(voice.synthesize(text))
        rate = int(voice.config.sample_rate)
        if not chunks:
            return np.zeros(0, dtype=np.float32), rate
        return np.concatenate([c.audio_float_array for c in chunks]).astype(np.float32), rate

    def _split(self, spans: Sequence[Span], language: str) -> tuple[np.ndarray, int]:
        """Each span with the voice of its language, at the rate of the voice of the sentence."""
        rate = int(self._voices[language].config.sample_rate)
        parts: list[np.ndarray] = []
        for span in spans:
            if not _WORD_CHAR.search(span.text):
                continue                    # only spaces or punctuation: no speech
            span_language = span.language if span.language in self._voices else language
            samples, span_rate = self._synthesize(span.text.strip(), span_language)
            parts.append(_trim(_resample(samples, span_rate, rate), rate))
        if not parts:
            return np.zeros(0, dtype=np.float32), rate
        return np.concatenate(parts), rate

    def _phoneme_text(self, spans: Sequence[Span], language: str) -> str:
        """The sentence for the voice of ``language``: each span of another language as raw phonemes.

        The voice of the span language makes the phonemes with its espeak rules. Piper reads
        ``[[ phonemes ]]`` in a text as phonemes.
        """
        text = ""
        for span in spans:
            voice = self._voices.get(span.language)
            if span.language == language or voice is None:
                text += span.text
                continue
            phonemes = "".join("".join(sentence) for sentence in voice.phonemize(span.text))
            phonemes = phonemes.strip().strip(_PHONEME_END).strip()
            text += f"[[ {phonemes} ]]" if phonemes else span.text
        return text


SPLIT_SILENCE_LEVEL = 0.01    # samples below this level at the ends of a span are silence
SPLIT_PAD_S = 0.04            # silence kept at each end of a span


def _trim(samples: np.ndarray, rate: int) -> np.ndarray:
    """Cut the silence at the ends of a span to SPLIT_PAD_S, so that the spans join without long pauses."""
    loud = np.flatnonzero(np.abs(samples) >= SPLIT_SILENCE_LEVEL)
    if not len(loud):
        return samples
    pad = int(SPLIT_PAD_S * rate)
    return samples[max(0, int(loud[0]) - pad):min(len(samples), int(loud[-1]) + 1 + pad)]


def _resample(samples: np.ndarray, rate: int, target: int) -> np.ndarray:
    """Linear resampling of mono float samples. The voices of one system usually have one rate."""
    if rate == target or not len(samples):
        return samples
    count = max(1, round(len(samples) * target / rate))
    positions = np.linspace(0, len(samples) - 1, count)
    return np.interp(positions, np.arange(len(samples)), samples).astype(np.float32)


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
