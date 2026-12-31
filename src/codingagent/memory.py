"""SQLite-backed session history and long-term project memory store."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from codingagent.types import Message


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class SessionSummary:
    """Lightweight metadata describing a persisted conversation session."""

    session_id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int


@dataclass
class MemoryEntry:
    """A persistent project-level note/fact remembered across sessions."""

    id: int
    key: str
    content: str
    tags: str
    updated_at: str


class StateStore:
    """Unified SQLite persistence for sessions and long-term project memory."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_session_seq
                    ON messages(session_id, seq);

                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key TEXT UNIQUE NOT NULL,
                    content TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

    def create_session(self, title: str = "New Session", session_id: Optional[str] = None) -> str:
        sid = session_id or uuid.uuid4().hex[:10]
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO sessions (session_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (sid, title[:120], now, now),
            )
        return sid

    def save_messages(self, session_id: str, messages: List[Message], title: Optional[str] = None) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO sessions (session_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (session_id, (title or "Session")[:120], now, now),
            )
            if title:
                conn.execute(
                    "UPDATE sessions SET title = ?, updated_at = ? WHERE session_id = ?",
                    (title[:120], now, session_id),
                )
            else:
                conn.execute(
                    "UPDATE sessions SET updated_at = ? WHERE session_id = ?",
                    (now, session_id),
                )
            conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            conn.executemany(
                """
                INSERT INTO messages (session_id, seq, payload, created_at)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (session_id, idx, json.dumps(msg.to_dict(), ensure_ascii=False), now)
                    for idx, msg in enumerate(messages)
                ],
            )

    def load_messages(self, session_id: str) -> List[Message]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload FROM messages WHERE session_id = ? ORDER BY seq ASC",
                (session_id,),
            ).fetchall()
        return [Message.from_dict(json.loads(row["payload"])) for row in rows]

    def list_sessions(self, limit: int = 20) -> List[SessionSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.session_id, s.title, s.created_at, s.updated_at,
                       COUNT(m.id) AS message_count
                FROM sessions s
                LEFT JOIN messages m ON m.session_id = s.session_id
                GROUP BY s.session_id
                ORDER BY s.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            SessionSummary(
                session_id=row["session_id"],
                title=row["title"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                message_count=int(row["message_count"]),
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Long-term memory management
    # ------------------------------------------------------------------

    def upsert_memory(self, key: str, content: str, tags: str = "") -> MemoryEntry:
        now = _utc_now()
        clean_key = key.strip()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memories (key, content, tags, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    content = excluded.content,
                    tags = excluded.tags,
                    updated_at = excluded.updated_at
                """,
                (clean_key, content.strip(), tags.strip(), now, now),
            )
            row = conn.execute(
                "SELECT id, key, content, tags, updated_at FROM memories WHERE key = ?",
                (clean_key,),
            ).fetchone()
        return MemoryEntry(
            id=int(row["id"]),
            key=row["key"],
            content=row["content"],
            tags=row["tags"],
            updated_at=row["updated_at"],
        )

    def search_memories(self, query: str = "", limit: int = 10) -> List[MemoryEntry]:
        with self._connect() as conn:
            if not query.strip():
                rows = conn.execute(
                    """
                    SELECT id, key, content, tags, updated_at
                    FROM memories
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            else:
                pattern = f"%{query.strip()}%"
                rows = conn.execute(
                    """
                    SELECT id, key, content, tags, updated_at
                    FROM memories
                    WHERE key LIKE ? OR content LIKE ? OR tags LIKE ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (pattern, pattern, pattern, limit),
                ).fetchall()
        return [
            MemoryEntry(
                id=int(row["id"]),
                key=row["key"],
                content=row["content"],
                tags=row["tags"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]
