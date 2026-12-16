"""SQLite storage for the web version: one autosave and named slots per player."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS autosaves (
    player_id TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS saves (
    player_id TEXT NOT NULL,
    name TEXT NOT NULL,
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (player_id, name)
);
"""


class Database:
    def __init__(self, path: str | Path) -> None:
        if str(path) != ":memory:":
            Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
            path = Path(path).expanduser()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    def _exec(self, sql: str, params: tuple = ()) -> list[tuple]:
        with self._lock:
            cur = self._conn.execute(sql, params)
            rows = cur.fetchall()
            self._conn.commit()
            return rows

    def autosave(self, player_id: str, data: str) -> None:
        self._exec(
            "INSERT INTO autosaves (player_id, data) VALUES (?, ?) "
            "ON CONFLICT(player_id) DO UPDATE SET data = excluded.data, "
            "updated_at = CURRENT_TIMESTAMP",
            (player_id, data),
        )

    def load_autosave(self, player_id: str) -> str | None:
        rows = self._exec("SELECT data FROM autosaves WHERE player_id = ?", (player_id,))
        return rows[0][0] if rows else None

    def clear_autosave(self, player_id: str) -> None:
        self._exec("DELETE FROM autosaves WHERE player_id = ?", (player_id,))

    def slots(self, player_id: str) -> "PlayerSaves":
        return PlayerSaves(self, player_id)


class PlayerSaves:
    """The engine's SaveStore, scoped to one player."""

    def __init__(self, db: Database, player_id: str) -> None:
        self.db, self.player_id = db, player_id

    def save(self, name: str, data: str) -> None:
        self.db._exec(
            "INSERT INTO saves (player_id, name, data) VALUES (?, ?, ?) "
            "ON CONFLICT(player_id, name) DO UPDATE SET data = excluded.data, "
            "updated_at = CURRENT_TIMESTAMP",
            (self.player_id, name[:40], data),
        )

    def load(self, name: str) -> str | None:
        rows = self.db._exec(
            "SELECT data FROM saves WHERE player_id = ? AND name = ?",
            (self.player_id, name[:40]),
        )
        return rows[0][0] if rows else None
