"""SQLite storage for conversation history and operation outcomes."""

from pathlib import Path
import sqlite3
from uuid import uuid4


class Store:
    def __init__(self, home: Path):
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(home / "workagent.sqlite3")
        self.db.row_factory = sqlite3.Row
        try:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                version = self.db.execute("PRAGMA user_version").fetchone()[0]
                if version > 2:
                    raise RuntimeError("此数据目录需要更新版本的 WorkAgent")
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP)"
                )
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS messages("
                    "seq INTEGER PRIMARY KEY, session_id TEXT NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL)"
                )
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS audit("
                    "seq INTEGER PRIMARY KEY, tool TEXT, source TEXT, actor TEXT, outcome TEXT, "
                    "created TEXT DEFAULT CURRENT_TIMESTAMP)"
                )
                if version < 2:
                    self.db.execute("ALTER TABLE sessions ADD COLUMN title TEXT")
                    self.db.execute("ALTER TABLE messages ADD COLUMN created TEXT")
                    self.db.execute("CREATE INDEX messages_session ON messages(session_id, seq)")
                    self.db.execute("PRAGMA user_version = 2")
        except Exception:
            self.db.close()
            raise

    def session(self, existing: str | None = None) -> str:
        if existing and self.db.execute("SELECT id FROM sessions WHERE id = ?", (existing,)).fetchone():
            return existing
        ident = uuid4().hex
        with self.db:
            self.db.execute("INSERT INTO sessions(id) VALUES (?)", (ident,))
        return ident

    def append(self, session: str, role: str, text: str) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO messages(session_id, role, text, created) "
                "VALUES (?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))", (session, role, text)
            )

    def history(self, session: str) -> list[dict]:
        return [dict(row) for row in self.db.execute(
            "SELECT role, text, created FROM (SELECT seq, role, text, created FROM messages WHERE session_id = ? "
            "ORDER BY seq DESC LIMIT 200) ORDER BY seq", (session,)
        )]

    def sessions(self, *, only: str | None = None) -> list[dict]:
        condition, args = ("WHERE s.id = ?", (only,)) if only is not None else ("", ())
        return [dict(row) for row in self.db.execute(
            f"""
            SELECT s.id,
                   coalesce(s.title, (
                     SELECT substr(m.text, 1, 48) FROM messages m
                     WHERE m.session_id = s.id AND m.role = 'user' ORDER BY m.seq LIMIT 1
                   ), '新会话') AS title,
                   coalesce((
                     SELECT m.created FROM messages m WHERE m.session_id = s.id ORDER BY m.seq DESC LIMIT 1
                   ), replace(s.created, ' ', 'T') || 'Z') AS updated,
                   (SELECT count(*) FROM messages m WHERE m.session_id = s.id) AS count
            FROM sessions s {condition}
            ORDER BY updated DESC, s.rowid DESC
            """, args
        )]

    def rename(self, session: str, title: str) -> None:
        with self.db:
            self.db.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session))

    def clear(self, session: str | None, *, delete: bool = False) -> None:
        with self.db:
            self.db.execute("DELETE FROM messages WHERE session_id = coalesce(?, session_id)", (session,))
            if delete:
                self.db.execute("DELETE FROM sessions WHERE id = coalesce(?, id)", (session,))

    def audit(self, tool: str, source: str, actor: str, outcome: str) -> None:
        with self.db:
            self.db.execute("INSERT INTO audit(tool, source, actor, outcome) VALUES (?,?,?,?)",
                            (tool, source, actor, outcome))

    def close(self) -> None:
        self.db.close()
