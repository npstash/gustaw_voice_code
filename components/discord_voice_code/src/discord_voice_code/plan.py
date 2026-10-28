"""Which models the configuration uses, and where their files are (SRS.md, REQ-006 and REQ-077)."""
from __future__ import annotations

from pathlib import Path

LANGUAGES = ("en", "pl")


class ModelPlan:
    """The models of each stage and language. All of them load at start (REQ-006)."""

    def __init__(self, conf_get, models_dir: Path):
        self.get = conf_get
        self.models = conf_get("models")
        self.dir = Path(models_dir)

    def whisper_names(self) -> tuple[str, str]:
        """The accurate model (short utterances) and the fast model (long utterances)."""
        return self.get("transcription.models.accurate"), self.get("transcription.models.fast")

    def voice_name(self, language: str) -> str:
        return self.get(f"feedback.voices.{language}")

    def vad_name(self) -> str:
        return self.get("vad.model")

    def names(self) -> list[str]:
        """All models that the configuration uses."""
        names = [*self.whisper_names(), *(self.voice_name(lang) for lang in LANGUAGES), self.vad_name()]
        return list(dict.fromkeys(names))

    def folder(self, name: str) -> Path:
        return self.dir / name

    def file(self, name: str, suffix: str) -> Path:
        """The first file of a model with the suffix, from the configured files of the model."""
        entry = self.models[name]
        for item in entry.get("files") or []:
            rel = item if isinstance(item, str) else Path(item["url"]).name
            if rel.endswith(suffix):
                return self.folder(name) / rel
        for path in sorted(self.folder(name).rglob(f"*{suffix}")):
            return path
        raise FileNotFoundError(f"the model {name} has no file *{suffix}")
