"""Memorias declaradas e preferencias em SQLite local, sem coleta automatica."""
from dataclasses import dataclass
from contextlib import contextmanager
from pathlib import Path
import re
import sqlite3
import unicodedata

from .config import ROOT


DEFAULT_DB = ROOT / "data" / "luffy" / "state.sqlite3"
SECRET_WORDS = re.compile(r"\b(senha|password|token|api.key|chave privada|private key|credencial|secret|segredo)\b", re.I)


def normalize_key(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    return " ".join(value.strip().split())


@dataclass(frozen=True)
class Memory:
    id: int
    kind: str
    key: str
    value: str


class SQLiteMemoryStore:
    def __init__(self, path: Path = DEFAULT_DB):
        self.path = Path(path)

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("CREATE TABLE IF NOT EXISTS memories ("
                   "id INTEGER PRIMARY KEY, kind TEXT NOT NULL, key TEXT NOT NULL, "
                   "value TEXT NOT NULL, normalized_key TEXT NOT NULL, "
                   "UNIQUE(kind, normalized_key))")
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _validate(kind: str, key: str, value: str):
        if kind not in ("fact", "preference"):
            raise ValueError("Tipo deve ser fact ou preference")
        if not key.strip() or len(key) > 80 or not value.strip() or len(value) > 500:
            raise ValueError("Chave ou valor vazio ou longo demais")
        if SECRET_WORDS.search(key) or SECRET_WORDS.search(value):
            raise ValueError("Segredos e credenciais nao podem ser salvos")

    def list(self) -> list[Memory]:
        with self._connect() as db:
            rows = db.execute("SELECT id,kind,key,value FROM memories ORDER BY id").fetchall()
        return [Memory(*row) for row in rows]

    def find(self, kind: str, key: str) -> Memory | None:
        with self._connect() as db:
            row = db.execute("SELECT id,kind,key,value FROM memories WHERE kind=? AND normalized_key=?",
                             (kind, normalize_key(key))).fetchone()
        return Memory(*row) if row else None

    def add(self, kind: str, key: str, value: str) -> Memory:
        self._validate(kind, key, value)
        with self._connect() as db:
            count, size = db.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(key)+LENGTH(value)),0) "
                                     "FROM memories").fetchone()
            if count >= 100 or size + len(key) + len(value) > 8000:
                raise ValueError("Limite da memoria persistente atingido; revise as entradas existentes")
            try:
                db.execute("INSERT INTO memories(kind,key,value,normalized_key) VALUES(?,?,?,?)",
                           (kind, key.strip(), value.strip(), normalize_key(key)))
            except sqlite3.IntegrityError as exc:
                raise ValueError("Memoria existente; use edit para atualizar") from exc
        return self.find(kind, key)

    def edit(self, memory_id: int, value: str) -> Memory:
        with self._connect() as db:
            row = db.execute("SELECT kind,key FROM memories WHERE id=?", (memory_id,)).fetchone()
            if not row:
                raise ValueError("Memoria nao encontrada")
            self._validate(row[0], row[1], value)
            size = db.execute("SELECT COALESCE(SUM(LENGTH(key)+LENGTH(value)),0) "
                              "FROM memories WHERE id<>?", (memory_id,)).fetchone()[0]
            if size + len(row[1]) + len(value) > 8000:
                raise ValueError("Limite da memoria persistente atingido")
            db.execute("UPDATE memories SET value=? WHERE id=?", (value.strip(), memory_id))
        return self.find(row[0], row[1])

    def remove(self, memory_id: int) -> bool:
        with self._connect() as db:
            count = db.execute("DELETE FROM memories WHERE id=?", (memory_id,)).rowcount
        return bool(count)

    def clear(self) -> int:
        with self._connect() as db:
            count = db.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
            db.execute("DELETE FROM memories")
        return count
