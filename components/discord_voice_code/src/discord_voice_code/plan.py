"""Which models the configuration uses, and where their files are (SRS.md, REQ-006 and REQ-077)."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from voice_code_common.config import ConfigError, as_str
from voice_code_common.jsontypes import JsonObject, JsonValue

LANGUAGES = ("en", "pl")


class ModelPlan:
    """The models of each stage and language. All of them load at start (REQ-006)."""

    def __init__(self, conf_get: Callable[[str], JsonValue], models_dir: Path):
        self.get = conf_get
        models = conf_get("models")
        if not isinstance(models, dict):
            raise ConfigError("the section models is no mapping")
        self.models: JsonObject = models
        self.dir = Path(models_dir)

    def _str(self, key: str) -> str:
        return as_str(key, self.get(key))

    def whisper_names(self) -> tuple[str, str]:
        """The accurate model (short utterances) and the fast model (long utterances)."""
        return self._str("transcription.models.accurate"), self._str("transcription.models.fast")

    def voice_name(self, language: str) -> str:
        return self._str(f"feedback.voices.{language}")

    def vad_name(self) -> str:
        return self._str("vad.model")

    def names(self) -> list[str]:
        """All models that the configuration uses."""
        names = [*self.whisper_names(), *(self.voice_name(lang) for lang in LANGUAGES), self.vad_name()]
        return list(dict.fromkeys(names))

    def folder(self, name: str) -> Path:
        return self.dir / name

    def file(self, name: str, suffix: str) -> Path:
        """The first file of a model with the suffix, from the configured files of the model."""
        entry = self.models[name]
        files = entry.get("files") if isinstance(entry, dict) else None
        for item in files if isinstance(files, list) else []:
            if isinstance(item, str):
                rel = item
            elif isinstance(item, dict) and isinstance(item.get("url"), str):
                rel = Path(str(item["url"])).name
            else:
                continue
            if rel.endswith(suffix):
                return self.folder(name) / rel
        for path in sorted(self.folder(name).rglob(f"*{suffix}")):
            return path
        raise FileNotFoundError(f"the model {name} has no file *{suffix}")
