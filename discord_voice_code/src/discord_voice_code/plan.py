"""Which model files the configuration uses (DESIGN.md, sections 11 and 17.2)."""
from __future__ import annotations

from pathlib import Path

from .downloader import ModelFile, files_of, path_of


class ModelPlan:
    """Which model files each language needs (DESIGN.md, section 11)."""

    def __init__(self, conf_get, models_dir: Path):
        self.get = conf_get
        self.models = conf_get("models")
        self.dir = Path(models_dir)

    @property
    def mode(self) -> str:
        return self.get("language.mode")

    def whisper_name(self, language: str) -> str:
        if self.mode == "multilingual":
            return self.get("transcription.models.multilingual")
        return self.get(f"transcription.models.{language}")

    def whisper_language(self, language: str) -> str:
        return "auto" if self.mode == "multilingual" else language

    def voice_name(self, language: str) -> str:
        return self.get(f"feedback.voices.{language}")

    def names(self) -> list[str]:
        """All models that the configuration uses. In single mode: the models of both languages."""
        names: list[str] = []
        if self.mode == "multilingual":
            names.append(self.get("transcription.models.multilingual"))
        else:
            names += [self.get("transcription.models.en"), self.get("transcription.models.pl")]
        names += [self.voice_name("en"), self.voice_name("pl")]
        if self.get("repair.enabled"):
            names.append(self.get("repair.model"))
        return list(dict.fromkeys(names))

    def files(self) -> list[ModelFile]:
        return files_of(self.models, self.names())

    def first_path(self, name: str, suffix: str = "") -> Path:
        for model_file in files_of(self.models, [name]):
            if not suffix or model_file.name.endswith(suffix):
                return path_of(self.dir, model_file)
        raise FileNotFoundError(f"the model {name} has no file {suffix}")
