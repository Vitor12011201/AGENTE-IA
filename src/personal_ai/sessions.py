"""Registro local de IDs; o historico da conversa continua pertencendo ao Hermes."""
from dataclasses import dataclass
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import uuid

from .memory import DEFAULT_DB


@dataclass(frozen=True)
class Session:
    id: str
    created_at: str
    current: bool


class SQLiteSessionStore:
    def __init__(self, path: Path = DEFAULT_DB):
        self.path = Path(path)

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, "
                   "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        db.execute("CREATE TABLE IF NOT EXISTS session_state (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        try:
            with db:
                yield db
        finally:
            db.close()

    def current(self) -> str:
        with self._connect() as db:
            row = db.execute("SELECT value FROM session_state WHERE name='current'").fetchone()
            if row:
                return row[0]
            sid = "luffy-" + uuid.uuid4().hex
            db.execute("INSERT INTO sessions(id) VALUES(?)", (sid,))
            db.execute("INSERT INTO session_state(name,value) VALUES('current',?)", (sid,))
            return sid

    def new(self) -> str:
        sid = "luffy-" + uuid.uuid4().hex
        with self._connect() as db:
            db.execute("INSERT INTO sessions(id) VALUES(?)", (sid,))
            db.execute("INSERT INTO session_state(name,value) VALUES('current',?) "
                       "ON CONFLICT(name) DO UPDATE SET value=excluded.value", (sid,))
        return sid

    def use(self, sid: str) -> str:
        with self._connect() as db:
            if not db.execute("SELECT 1 FROM sessions WHERE id=?", (sid,)).fetchone():
                raise ValueError("Sessao desconhecida")
            db.execute("INSERT INTO session_state(name,value) VALUES('current',?) "
                       "ON CONFLICT(name) DO UPDATE SET value=excluded.value", (sid,))
        return sid

    def list(self) -> list[Session]:
        with self._connect() as db:
            current = db.execute("SELECT value FROM session_state WHERE name='current'").fetchone()
            rows = db.execute("SELECT id,created_at FROM sessions ORDER BY created_at,id").fetchall()
        return [Session(sid, created, bool(current and sid == current[0])) for sid, created in rows]
