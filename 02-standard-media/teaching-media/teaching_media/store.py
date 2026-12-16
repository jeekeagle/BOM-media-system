import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class Session:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def put(self, kind: str, key: str, value: dict) -> None:
        self.connection.execute(
            "INSERT INTO records(kind,id,payload) VALUES(?,?,?)",
            (kind, key, json.dumps(value, ensure_ascii=False)),
        )

    def get(self, kind: str, key: str) -> dict | None:
        row = self.connection.execute(
            "SELECT payload FROM records WHERE kind=? AND id=?", (kind, key)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def update(self, kind: str, key: str, value: dict) -> None:
        self.connection.execute(
            "UPDATE records SET payload=? WHERE kind=? AND id=?",
            (json.dumps(value, ensure_ascii=False), kind, key),
        )

    def decision(self, attempt_id: str, event_id: str) -> tuple[dict, str | None] | None:
        row = self.connection.execute(
            """SELECT payload,fingerprint FROM event_decisions
               WHERE attempt_id=? AND event_id=?""",
            (attempt_id, event_id),
        ).fetchone()
        return (json.loads(row[0]), row[1]) if row else None

    def record_decision(self, attempt_id: str, event_id: str, value: dict, fingerprint: str):
        self.connection.execute(
            """INSERT INTO event_decisions(attempt_id,event_id,payload,fingerprint)
               VALUES(?,?,?,?)""",
            (attempt_id, event_id, json.dumps(value, ensure_ascii=False), fingerprint),
        )

    def update_decision(self, attempt_id: str, event_id: str, value: dict) -> None:
        self.connection.execute(
            "UPDATE event_decisions SET payload=? WHERE attempt_id=? AND event_id=?",
            (json.dumps(value, ensure_ascii=False), attempt_id, event_id),
        )


class Store:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or os.getenv("TEACHING_MEDIA_DB", "teaching-media.sqlite3")).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.session(write=True) as db:
            db.connection.execute(
                """CREATE TABLE IF NOT EXISTS records (
                    kind TEXT NOT NULL,
                    id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    PRIMARY KEY (kind, id)
                )"""
            )
            db.connection.execute(
                """CREATE TABLE IF NOT EXISTS event_decisions (
                    attempt_id TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    fingerprint TEXT,
                    PRIMARY KEY (attempt_id, event_id)
                )"""
            )
            columns = db.connection.execute("PRAGMA table_info(event_decisions)").fetchall()
            if "fingerprint" not in {column[1] for column in columns}:
                db.connection.execute("ALTER TABLE event_decisions ADD COLUMN fingerprint TEXT")
                db.connection.execute(
                    """INSERT OR IGNORE INTO records(kind,id,payload)
                       SELECT 'submission',attempt_id,json_object('event_id',event_id)
                       FROM event_decisions
                       WHERE json_extract(payload,'$.media.media_type')='evidence_feedback'
                       ORDER BY rowid"""
                )

    @contextmanager
    def session(self, *, write: bool = False) -> Iterator[Session]:
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield Session(connection)
            connection.commit()
        finally:
            connection.close()
