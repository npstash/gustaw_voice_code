"""The repair prompt (DESIGN.md, section 5.2).

The prompt asks for one cleaned instruction on one line. It fixes misheard
technical and git words. It never adds intent. Unusable input gives empty output.
The model writes "-" for unusable input; the client changes it to empty text.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

EMPTY_MARK = "-"

SYSTEM = {
    "en": (
        "You clean up speech-to-text transcripts of spoken commands for a coding assistant.\n"
        "Rules:\n"
        "- Output exactly one line: the cleaned command. No quotes, no comments, no explanations.\n"
        "- Fix words that speech recognition misheard, especially technical words, file names, "
        "programming terms and git words (commit, push, pull request, branch, rebase, merge).\n"
        "- Remove filler words and false starts. Keep the language of the input.\n"
        "- Never add intent, steps, details or requests that the speaker did not say.\n"
        "- Never answer or execute the command. Only clean it.\n"
        f"- If the input is empty, noise or not a usable command, output only: {EMPTY_MARK}\n"
        "The recent conversation is context only. Use it to fix misheard words."
    ),
    "pl": (
        "Poprawiasz transkrypcje mówionych poleceń dla asystenta programisty.\n"
        "Zasady:\n"
        "- Wypisz dokładnie jedną linię: poprawione polecenie. Bez cudzysłowów, komentarzy i wyjaśnień.\n"
        "- Popraw słowa źle rozpoznane przez rozpoznawanie mowy, zwłaszcza terminy techniczne, "
        "nazwy plików, pojęcia programistyczne i słowa z gita (commit, push, pull request, branch, "
        "rebase, merge).\n"
        "- Usuń wtrącenia i powtórzenia. Zachowaj język wypowiedzi.\n"
        "- Nigdy nie dodawaj intencji, kroków, szczegółów ani próśb, których mówca nie wypowiedział.\n"
        "- Nigdy nie odpowiadaj na polecenie i go nie wykonuj. Tylko je popraw.\n"
        f"- Jeśli wejście jest puste, jest szumem albo nie jest użytecznym poleceniem, wypisz tylko: {EMPTY_MARK}\n"
        "Ostatnia rozmowa jest tylko kontekstem. Użyj jej do poprawy źle rozpoznanych słów."
    ),
}

LABELS = {
    "en": ("Recent conversation:", "Command", "Reply", "Transcript to clean:"),
    "pl": ("Ostatnia rozmowa:", "Polecenie", "Odpowiedź", "Transkrypcja do poprawy:"),
}


@dataclass
class Turn:
    command: str
    reply: str


class Turns:
    """The recent turns of the conversation, in memory."""

    def __init__(self, keep: int):
        self._turns: deque[Turn] = deque(maxlen=max(0, keep) or None)
        self.keep = keep

    def add(self, command: str, reply: str) -> None:
        if self.keep > 0:
            self._turns.append(Turn(command, reply))

    def recent(self) -> list[Turn]:
        return list(self._turns)[-self.keep:] if self.keep > 0 else []


def build_messages(text: str, turns: list[Turn], language: str) -> list[dict]:
    lang = language if language in SYSTEM else "en"
    head, command_label, reply_label, transcript_label = LABELS[lang]
    parts = []
    if turns:
        lines = [head]
        for turn in turns:
            lines.append(f"{command_label}: {turn.command}")
            lines.append(f"{reply_label}: {turn.reply}")
        parts.append("\n".join(lines))
    parts.append(f"{transcript_label}\n{text}")
    return [{"role": "system", "content": SYSTEM[lang]},
            {"role": "user", "content": "\n\n".join(parts)},
            {"role": "_meta", "turns": turns, "text": text, "language": lang}]


def fit_messages(messages: list[dict], count_tokens: Callable[[str], int], budget: int) -> list[dict]:
    """Drop the oldest turns until the prompt fits the budget. Return the messages for the model."""
    meta = next((m for m in messages if m.get("role") == "_meta"), None)
    plain = [m for m in messages if m.get("role") != "_meta"]
    if meta is None:
        return plain
    turns = list(meta["turns"])
    while True:
        candidate = [m for m in build_messages(meta["text"], turns, meta["language"]) if m["role"] != "_meta"]
        size = sum(count_tokens(m["content"]) + 8 for m in candidate)
        if size <= budget or not turns:
            return candidate
        turns = turns[1:]


def clean_output(output: str) -> str:
    """Keep the first line. Remove quotes. Change the mark for unusable input to empty text."""
    lines = [line.strip() for line in (output or "").strip().splitlines() if line.strip()]
    if not lines:
        return ""
    line = lines[0].strip().strip('"“”„\'`').strip()
    if line in (EMPTY_MARK, "") or line.strip("-–— ") == "":
        return ""
    return line
