"""Immutable published agent versions with editable drafts, stored in SQLite."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager, closing
from pathlib import Path
from threading import RLock

from .prompt_registry import list_prompts
from .theories import list_theories

LOCK = RLock()
FLOW_AGENTS = [
    ("workflow.dispatch", "理论调度智能体", "workflow", "依据问题提名并排序相关理论视角。"),
    ("workflow.evaluate", "候选评估智能体", "workflow", "从相关性、机制解释力、证据可验证性和互补性评估候选。"),
    ("workflow.report", "报告生成智能体", "workflow", "把分析结果整合为稳定协议和可读 Markdown 报告。"),
]


def _path():
    return Path(os.getenv("YXL_AGENT_VERSION_DB", "data/agent-versions.sqlite3"))


@contextmanager
def connect():
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS agent_versions(
        agent_id TEXT NOT NULL, version INTEGER NOT NULL, status TEXT NOT NULL,
        body TEXT NOT NULL, change_note TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY(agent_id,version))""")
    db.execute("""CREATE TABLE IF NOT EXISTS agent_heads(
        agent_id TEXT PRIMARY KEY, published_version INTEGER NOT NULL,
        draft_version INTEGER)""")
    with closing(db), db:
        yield db


def _seed():
    with LOCK, connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT COUNT(*) FROM agent_heads").fetchone()[0] == len(list_theories(limit=200)) + len(FLOW_AGENTS):
            return
        agents = [{"id": i, "name": t.name, "kind": "theory", "essence": t.summary or t.category,
                   "content": "", "prompt": "", "source": "catalog"} for i, t in
                  ((x.id, x) for x in list_theories(limit=200))]
        prompts = {p.theory_id: p.content for p in list_prompts()}
        for item in agents:
            item["prompt"] = prompts.get(item["id"], "")
        agents += [{"id": i, "name": n, "kind": kind, "essence": essence,
                    "content": essence, "prompt": "", "source": "system"} for i, n, kind, essence in FLOW_AGENTS]
        for item in agents:
            if db.execute("SELECT 1 FROM agent_heads WHERE agent_id=?", (item["id"],)).fetchone():
                continue
            body = json.dumps(item, ensure_ascii=False)
            db.execute("INSERT INTO agent_versions VALUES(?,?,?,?,?,datetime('now'))",
                       (item["id"], 1, "published", body, "导入初始版本"))
            db.execute("INSERT INTO agent_heads VALUES(?,1,NULL)", (item["id"],))


def _entry(row):
    body = json.loads(row["body"])
    body.update(version=row["version"], status=row["status"], change_note=row["change_note"],
                created_at=row["created_at"],
                sha256=hashlib.sha256(row["body"].encode()).hexdigest())
    return body


def list_agents():
    _seed()
    with LOCK, connect() as db:
        rows = db.execute("""SELECT h.agent_id,h.published_version,h.draft_version,
            p.body published_body,p.change_note published_note,p.created_at published_at,
            d.body draft_body,d.change_note draft_note,d.created_at draft_at
            FROM agent_heads h JOIN agent_versions p ON p.agent_id=h.agent_id AND p.version=h.published_version
            LEFT JOIN agent_versions d ON d.agent_id=h.agent_id AND d.version=h.draft_version
            ORDER BY CASE WHEN h.agent_id LIKE 'theory.%' THEN 0 ELSE 1 END,h.agent_id""").fetchall()
        result = []
        for row in rows:
            pub = _entry({"body": row["published_body"], "version": row["published_version"],
                          "status": "published", "change_note": row["published_note"], "created_at": row["published_at"]})
            draft = _entry({"body": row["draft_body"], "version": row["draft_version"],
                            "status": "draft", "change_note": row["draft_note"], "created_at": row["draft_at"]}) if row["draft_body"] else None
            result.append({"id": row["agent_id"], "published": pub, "draft": draft})
        return result


def versions(agent_id: str):
    _seed()
    with LOCK, connect() as db:
        if not db.execute("SELECT 1 FROM agent_heads WHERE agent_id=?", (agent_id,)).fetchone():
            return None
        return [_entry(row) for row in db.execute(
            "SELECT * FROM agent_versions WHERE agent_id=? ORDER BY version DESC", (agent_id,))]


def save_draft(agent_id: str, body: dict, note: str):
    _seed()
    with LOCK, connect() as db:
        db.execute("BEGIN IMMEDIATE")
        head = db.execute("SELECT * FROM agent_heads WHERE agent_id=?", (agent_id,)).fetchone()
        if not head:
            return None
        current = head["draft_version"] or head["published_version"]
        row = db.execute("SELECT body FROM agent_versions WHERE agent_id=? AND version=?", (agent_id, current)).fetchone()
        merged = json.loads(row["body"])
        merged.update(body)
        merged["id"] = agent_id
        version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM agent_versions WHERE agent_id=?", (agent_id,)).fetchone()[0]
        canonical = json.dumps(merged, ensure_ascii=False, sort_keys=True)
        db.execute("INSERT INTO agent_versions VALUES(?,?,?,?,?,datetime('now'))",
                   (agent_id, version, "draft", canonical, note.strip() or "编辑草稿"))
        db.execute("UPDATE agent_heads SET draft_version=? WHERE agent_id=?", (version, agent_id))
        return _entry({"body": canonical, "version": version, "status": "draft",
                       "change_note": note.strip() or "编辑草稿", "created_at": ""})


def publish(agent_id: str, expected_version: int):
    _seed()
    published = None
    with LOCK, connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT draft_version FROM agent_heads WHERE agent_id=?", (agent_id,)).fetchone()
        if not row:
            return None
        if not row["draft_version"]:
            return {"error": "NO_DRAFT"}
        version = row["draft_version"]
        if version != expected_version:
            return {"error": "STALE_DRAFT"}
        db.execute("UPDATE agent_versions SET status='published' WHERE agent_id=? AND version=?", (agent_id, version))
        db.execute("UPDATE agent_heads SET published_version=?,draft_version=NULL WHERE agent_id=?", (version, agent_id))
        published = version
    return next(x for x in versions(agent_id) if x["version"] == published)


def snapshot():
    _seed()
    with connect() as db:
        return {row['agent_id']: _entry(row) for row in db.execute(
            """SELECT v.* FROM agent_heads h JOIN agent_versions v
            ON v.agent_id=h.agent_id AND v.version=h.published_version""")}


def guidance(agent):
    return {key: agent[key] for key in ('name', 'essence', 'content', 'prompt')}


def published_prompt(agent_id: str):
    rows = versions(agent_id)
    if not rows:
        return None
    # The API response sorts by version, so use the head's active publication.
    with LOCK, connect() as db:
        row = db.execute("""SELECT v.body FROM agent_heads h JOIN agent_versions v
            ON v.agent_id=h.agent_id AND v.version=h.published_version WHERE h.agent_id=?""", (agent_id,)).fetchone()
        return json.loads(row["body"]).get("prompt") if row else None

