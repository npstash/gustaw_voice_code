"""The language of a reply (DESIGN.md, section 20.7)."""
from __future__ import annotations

from collections.abc import Callable, Iterable

Detect = Callable[[str], tuple[str, float] | None]


def lingua_detector(languages: Iterable[str]) -> Detect:
    """Make a detector that knows only the given ISO 639-1 codes."""
    from lingua import IsoCode639_1, LanguageDetectorBuilder, Language

    codes = {code: Language.from_iso_code_639_1(getattr(IsoCode639_1, code.upper())) for code in languages}
    if len(codes) < 2:
        only = next(iter(codes), None)
        return lambda text: (only, 1.0) if only else None
    detector = LanguageDetectorBuilder.from_languages(*codes.values()).build()
    back = {language: code for code, language in codes.items()}

    def detect(text: str) -> tuple[str, float] | None:
        values = detector.compute_language_confidence_values(text)
        if not values:
            return None
        best = values[0]
        return back[best.language], float(best.value)

    return detect


class ReplyLanguage:
    """The current reply language of the session."""

    def __init__(self, default: str, threshold: Callable[[], float], detect: Detect):
        self.default = default
        self.current = default
        self._threshold = threshold
        self._detect = detect

    def reset(self, default: str | None = None) -> None:
        if default:
            self.default = default
        self.current = self.default

    def set_detector(self, detect: Detect) -> None:
        self._detect = detect

    def update(self, text: str) -> str:
        """Detect the language of a reply. Keep the current language below the threshold."""
        if text.strip():
            found = self._detect(text)
            if found is not None and found[0] and found[1] >= self._threshold():
                self.current = found[0]
        return self.current
