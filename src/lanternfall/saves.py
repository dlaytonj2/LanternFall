"""File-based save slots for the terminal version."""

from __future__ import annotations

import re
from pathlib import Path


class FileSaveStore:
    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory).expanduser()

    def _path(self, name: str) -> Path:
        safe = re.sub(r"[^a-z0-9_-]", "_", name.lower())[:40] or "quicksave"
        return self.directory / f"{safe}.json"

    def save(self, name: str, data: str) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        self._path(name).write_text(data, "utf-8")

    def load(self, name: str) -> str | None:
        path = self._path(name)
        return path.read_text("utf-8") if path.exists() else None
