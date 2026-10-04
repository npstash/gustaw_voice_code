"""The model engines: transcription, repair and speech (DESIGN.md, sections 8, 10, 11 and 13).

Each heavy stage is a backend behind a small interface. Whisper and the repair
model are loaded before use and unloaded after use, one at a time.
The libraries are imported only here, and only when a stage runs.
"""
from __future__ import annotations

import gc
import threading
from pathlib import Path
from typing import Protocol

import numpy as np

from voice_code_common import logs

from . import audio

transcription_log = logs.get("transcription")
repair_log = logs.get("repair")
feedback_log = logs.get("feedback")

# One heavy model at a time.
HEAVY = threading.Lock()


class Transcriber(Protocol):
    def transcribe(self, pcm16k: bytes, model_path: Path, language: str) -> str: ...


class WhisperTranscriber:
    """whisper.cpp through pywhispercpp. Load, transcribe, unload."""

    def __init__(self, threads: int):
        self.threads = threads

    def transcribe(self, pcm16k: bytes, model_path: Path, language: str) -> str:
        from pywhispercpp.model import Model

        with HEAVY:
            model = Model(str(model_path), n_threads=self.threads, language=language,
                          print_progress=False, print_realtime=False, redirect_whispercpp_logs_to=None)
            try:
                segments = model.transcribe(audio.pcm16_to_float(pcm16k))
            finally:
                del model
                gc.collect()
        return " ".join(s.text.strip() for s in segments).strip()


class Repairer(Protocol):
    def repair(self, messages: list[dict], model_path: Path) -> str: ...


class LlamaRepairer:
    """llama.cpp through llama-cpp-python. Load, repair, unload."""

    def __init__(self, threads: int, context_tokens: int, max_tokens: int, temperature: float):
        self.threads = threads
        self.context_tokens = context_tokens
        self.max_tokens = max_tokens
        self.temperature = temperature

    def repair(self, messages: list[dict], model_path: Path) -> str:
        from llama_cpp import Llama

        with HEAVY:
            llm = Llama(model_path=str(model_path), n_ctx=self.context_tokens, n_threads=self.threads,
                        verbose=False)
            try:
                from .repair import fit_messages
                fitted = fit_messages(messages, lambda t: len(llm.tokenize(t.encode("utf-8"), add_bos=False)),
                                      self.context_tokens - self.max_tokens)
                answer = llm.create_chat_completion(messages=fitted, temperature=self.temperature,
                                                    max_tokens=self.max_tokens)
            finally:
                llm.close()
                del llm
                gc.collect()
        return (answer["choices"][0]["message"]["content"] or "").strip()


class Voice(Protocol):
    def speak(self, text: str) -> bytes: ...


class PiperVoices:
    """Piper voices. Keep the voices of the current languages in memory."""

    def __init__(self) -> None:
        self._voices: dict[str, object] = {}
        self._lock = threading.Lock()

    def load(self, languages_to_paths: dict[str, Path]) -> None:
        from piper import PiperVoice

        with self._lock:
            for language in list(self._voices):
                if language not in languages_to_paths:
                    del self._voices[language]
            for language, path in languages_to_paths.items():
                if language not in self._voices:
                    self._voices[language] = PiperVoice.load(str(path))
                    feedback_log.info("Voice loaded: %s (%s)", path.name, language)
            gc.collect()

    def languages(self) -> set[str]:
        return set(self._voices)

    def speak(self, text: str, language: str) -> bytes:
        """Return 48 kHz stereo PCM for the text."""
        with self._lock:
            voice = self._voices[language]
            chunks = list(voice.synthesize(text))
        if not chunks:
            return b""
        rate = chunks[0].sample_rate
        samples = np.concatenate([c.audio_float_array for c in chunks]).astype(np.float32)
        return audio.to_discord(samples, rate)
