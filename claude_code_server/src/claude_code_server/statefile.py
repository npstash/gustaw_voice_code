"""The saved session ID (DESIGN.md, section 20.2)."""
from __future__ import annotations

import json
import os
from pathlib import Path


class StateFile:
    def __init__(self, folder: Path):
        self.path = Path(folder) / "session.json"

    def read(self) -> str | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        value = data.get("session_id") if isinstance(data, dict) else None
        return value if isinstance(value, str) and value else None

    def write(self, session_id: str | None) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps({"session_id": session_id}) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)
