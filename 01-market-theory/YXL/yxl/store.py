import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .design import canonical
from .schema import Experience, IndividualState, Population, RunRecord

TERMINAL = {"succeeded", "partially_succeeded", "failed", "cancelled"}


def id_for(prefix):
    return f"{prefix}_{uuid4().hex}"


def utcnow():
    return datetime.now(UTC).isoformat()


class Fault(Exception):
    def __init__(self, status, code, message, *, retryable=False, details=None):
        self.status, self.code, self.message = status, code, message
        self.retryable, self.details = retryable, details or []
        super().__init__(message)


class Store:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS assets (
                    kind TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL,
                    PRIMARY KEY (kind, id, version)
                );
                CREATE TABLE IF NOT EXISTS workflows (
                    id TEXT PRIMARY KEY, body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workflow_studies (
                    workflow_id TEXT NOT NULL REFERENCES workflows(id),
                    study_id TEXT NOT NULL REFERENCES studies(id),
                    PRIMARY KEY (workflow_id, study_id)
                );
                CREATE TABLE IF NOT EXISTS studies (
                    id TEXT PRIMARY KEY, revision INTEGER NOT NULL, body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS preflights (
                    id TEXT PRIMARY KEY, study_id TEXT NOT NULL, digest TEXT NOT NULL,
                    expires INTEGER NOT NULL, snapshot TEXT NOT NULL, expected INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, study_id TEXT NOT NULL, status TEXT NOT NULL,
                    snapshot_id TEXT NOT NULL, snapshot TEXT NOT NULL, expected_units INTEGER NOT NULL,
                    completed_units INTEGER NOT NULL DEFAULT 0, used_credits INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, error_code TEXT, report TEXT,
                    idempotency_key TEXT NOT NULL, request_digest TEXT NOT NULL,
                    UNIQUE (study_id, idempotency_key)
                );
                CREATE TABLE IF NOT EXISTS responses (
                    run_id TEXT NOT NULL, idx INTEGER NOT NULL, segment_id TEXT NOT NULL,
                    item_id TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (run_id, idx)
                );
                CREATE TABLE IF NOT EXISTS strategies (
                    id TEXT PRIMARY KEY, parent_id TEXT REFERENCES strategies(id),
                    digest TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL,
                    study_id TEXT UNIQUE REFERENCES studies(id)
                );
                CREATE TABLE IF NOT EXISTS run_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL REFERENCES runs(id),
                    kind TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    body TEXT NOT NULL,
                    idempotency_key TEXT,
                    request_digest TEXT,
                    UNIQUE (run_id, kind, idempotency_key)
                );
                CREATE INDEX IF NOT EXISTS run_events_run_sequence ON run_events(run_id, sequence);
                CREATE TABLE IF NOT EXISTS population_jobs (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, request TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE, request_digest TEXT NOT NULL,
                    source_population_id TEXT, population_asset_id TEXT, life_story_generation TEXT,
                    error_code TEXT, error_message TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                INSERT INTO run_events (run_id, kind, created_at, body)
                    SELECT runs.id, 'status', runs.updated_at,
                           json_object('status', runs.status, 'completed_units', runs.completed_units,
                                       'error_code', runs.error_code, 'historical_snapshot', 1)
                    FROM runs
                    WHERE NOT EXISTS (SELECT 1 FROM run_events WHERE run_id=runs.id);
            """)

    def put_asset(self, kind, body, asset_id=None):
        with self.connect(write=True) as db:
            version = 1
            if asset_id is None:
                asset_id = id_for("pop" if kind == "populations" else "ins")
            else:
                current = db.execute(
                    "SELECT MAX(version) FROM assets WHERE kind=? AND id=?", (kind, asset_id)
                ).fetchone()[0]
                if current is None:
                    raise Fault(404, "ASSET_NOT_FOUND", "Asset not found")
                version = current + 1
            db.execute("INSERT INTO assets VALUES (?, ?, ?, ?)", (kind, asset_id, version, canonical(body)))
        return {"id": asset_id, "version": version}

    def asset(self, kind, asset_id, version):
        with self.connect() as db:
            row = db.execute("SELECT body FROM assets WHERE kind=? AND id=? AND version=?",
                             (kind, asset_id, version)).fetchone()
        if not row:
            raise Fault(404, "ASSET_NOT_FOUND", "Asset version not found")
        return json.loads(row["body"])

    def queue_population(self, key, body, fingerprint, *, enabled):
        with self.connect(write=True) as db:
            existing = db.execute("SELECT id, request_digest FROM population_jobs WHERE idempotency_key=?",
                                  (key,)).fetchone()
            if existing:
                if existing["request_digest"] != fingerprint:
                    raise Fault(409, "IDEMPOTENCY_CONFLICT", "This key was already used with another population job")
                return self.population_job(existing["id"], db), False
            if not enabled:
                raise Fault(503, "POPULATION_SOURCE_NOT_CONFIGURED", "Configure the original population connector")
            if db.execute("SELECT count(*) FROM population_jobs WHERE status IN ('queued', 'running')").fetchone()[0] >= 8:
                raise Fault(429, "POPULATION_QUEUE_FULL", "The population job queue is full", retryable=True)
            job_id, now = id_for("popjob"), utcnow()
            db.execute("""
                INSERT INTO population_jobs (id, status, request, idempotency_key, request_digest,
                                             source_population_id, created_at, updated_at)
                VALUES (?, 'queued', ?, ?, ?, ?, ?, ?)
            """, (job_id, canonical(body), key, fingerprint, body.get("source_population_id"), now, now))
            return self.population_job(job_id, db), True

    def population_job(self, job_id, db=None):
        if db is None:
            with self.connect() as db:
                return self.population_job(job_id, db)
        row = db.execute("SELECT * FROM population_jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise Fault(404, "POPULATION_JOB_NOT_FOUND", "Population job was not found")
        request = json.loads(row["request"])
        return {
            "id": row["id"], "kind": request["kind"], "external_ref": request.get("external_ref"),
            **{field: row[field] for field in ("status", "source_population_id", "error_code", "error_message",
                                               "created_at", "updated_at")},
            "population_ref": {"id": row["population_asset_id"], "version": 1} if row["population_asset_id"] else None,
            "life_story_generation": json.loads(row["life_story_generation"]) if row["life_story_generation"] else None,
        }

    def recover_population_jobs(self):
        with self.connect(write=True) as db:
            db.execute("""
                UPDATE population_jobs SET status='failed', error_code='POPULATION_JOB_INTERRUPTED',
                    error_message='The server restarted during execution. Check the source before resubmitting.',
                    updated_at=? WHERE status='running'
            """, (utcnow(),))
            return [row["id"] for row in db.execute(
                "SELECT id FROM population_jobs WHERE status='queued' ORDER BY created_at, id",
            )]

    def claim_population_job(self, job_id):
        with self.connect(write=True) as db:
            row = db.execute("""
                UPDATE population_jobs SET status='running', updated_at=? WHERE id=? AND status='queued'
                RETURNING request
            """, (utcnow(), job_id)).fetchone()
            return json.loads(row["request"]) if row else None

    def record_population_source(self, job_id, source_id, life_story_generation):
        with self.connect(write=True) as db:
            db.execute("""
                UPDATE population_jobs SET source_population_id=?, life_story_generation=?, updated_at=?
                WHERE id=? AND status='running'
            """, (source_id, canonical(life_story_generation), utcnow(), job_id))

    def finish_population_job(self, job_id, *, population=None, error=None):
        with self.connect(write=True) as db:
            if error:
                db.execute("""
                    UPDATE population_jobs SET status='failed', error_code=?, error_message=?, updated_at=?
                    WHERE id=? AND status='running'
                """, (error.code, error.message, utcnow(), job_id))
            else:
                asset_id = id_for("pop")
                db.execute("INSERT INTO assets VALUES ('populations', ?, 1, ?)", (asset_id, canonical(population)))
                db.execute("""
                    UPDATE population_jobs SET status='succeeded', population_asset_id=?, updated_at=?
                    WHERE id=? AND status='running'
                """, (asset_id, utcnow(), job_id))

    def put_workflow(self, workflow):
        with self.connect(write=True) as db:
            db.execute("INSERT INTO workflows VALUES (?, ?)", (workflow["id"], canonical(workflow)))
        return workflow

    def workflow(self, workflow_id):
        with self.connect() as db:
            row = db.execute("SELECT body FROM workflows WHERE id=?", (workflow_id,)).fetchone()
            if row is None:
                raise Fault(404, "WORKFLOW_NOT_FOUND", "Workflow draft was not found")
            links = db.execute("SELECT study_id FROM workflow_studies WHERE workflow_id=? ORDER BY study_id",
                               (workflow_id,)).fetchall()
        return {**json.loads(row["body"]), "simulation_study_ids": [link["study_id"] for link in links]}

    def put_study(self, body, study_id=None, expected_revision=None, *, workflow_id=None):
        if study_id is None:
            study_id, revision = id_for("stu"), 1
            with self.connect(write=True) as db:
                if workflow_id is not None and db.execute(
                    "SELECT 1 FROM workflows WHERE id=?", (workflow_id,),
                ).fetchone() is None:
                    raise Fault(404, "WORKFLOW_NOT_FOUND", "Workflow draft was not found")
                db.execute("INSERT INTO studies VALUES (?, ?, ?)", (study_id, revision, canonical(body)))
                if workflow_id is not None:
                    db.execute("INSERT INTO workflow_studies VALUES (?, ?)", (workflow_id, study_id))
        else:
            with self.connect(write=True) as db:
                if db.execute("SELECT 1 FROM strategies WHERE study_id=?", (study_id,)).fetchone():
                    raise Fault(409, "STRATEGY_STUDY_LOCKED", "Create and confirm a new strategy version to change this study")
                revision = self.study(study_id, db)["revision"] + 1
                if revision - 1 != expected_revision:
                    raise Fault(412, "REVISION_MISMATCH", "Read the most recent study revision before updating")
                db.execute("UPDATE studies SET revision=?, body=? WHERE id=?", (revision, canonical(body), study_id))
        return {"id": study_id, "revision": revision, **body}

    def put_strategy(self, body, fingerprint, parent_id):
        strategy_id = id_for("str")
        with self.connect(write=True) as db:
            if parent_id is not None:
                self.strategy(parent_id, db)
            db.execute("INSERT INTO strategies VALUES (?, ?, ?, ?, ?, NULL)",
                       (strategy_id, parent_id, fingerprint, canonical(body), utcnow()))
            return self.strategy(strategy_id, db)

    def strategy(self, strategy_id, db=None):
        if db is None:
            with self.connect() as db:
                return self.strategy(strategy_id, db)
        row = db.execute("SELECT * FROM strategies WHERE id=?", (strategy_id,)).fetchone()
        if row is None:
            raise Fault(404, "STRATEGY_NOT_FOUND", "Strategy version not found")
        return {"id": row["id"], "parent_strategy_id": row["parent_id"], "strategy_digest": row["digest"],
                "strategy_json": row["body"], "created_at": row["created_at"], "study_id": row["study_id"]}

    def confirm_strategy(self, strategy_id, fingerprint, template_assets, build_study):
        with self.connect(write=True) as db:
            record = self.strategy(strategy_id, db)
            if fingerprint != record["strategy_digest"]:
                raise Fault(409, "STRATEGY_DIGEST_MISMATCH", "Read and review the current strategy first")
            if record["study_id"] is None:
                refs = []
                for kind, body in template_assets:
                    asset_id = id_for("pop" if kind == "populations" else "ins")
                    db.execute("INSERT INTO assets VALUES (?, ?, 1, ?)", (kind, asset_id, canonical(body)))
                    refs.append({"id": asset_id, "version": 1})
                study_id = id_for("stu")
                study = build_study(*refs)
                db.execute("INSERT INTO studies VALUES (?, 1, ?)", (study_id, canonical(study)))
                db.execute("UPDATE strategies SET study_id=? WHERE id=?", (study_id, strategy_id))
            return self.strategy(strategy_id, db)

    def study(self, study_id, db=None):
        if db is None:
            with self.connect() as db:
                return self.study(study_id, db)
        row = db.execute("SELECT * FROM studies WHERE id=?", (study_id,)).fetchone()
        if not row:
            raise Fault(404, "STUDY_NOT_FOUND", "Study not found")
        return {"id": study_id, "revision": row["revision"], **json.loads(row["body"])}

    def put_preflight(self, study_id, digest, expires, snapshot, units):
        preflight_id = id_for("pf")
        with self.connect(write=True) as db:
            db.execute("DELETE FROM preflights WHERE expires < ?", (int(datetime.now(UTC).timestamp()),))
            db.execute("INSERT INTO preflights VALUES (?, ?, ?, ?, ?, ?)",
                       (preflight_id, study_id, digest, expires, canonical(snapshot), units))
        return preflight_id

    def put_run(self, study_id, key, request_digest, preflight_id, budget, revision_for):
        with self.connect(write=True) as db:
            existing = db.execute("SELECT * FROM runs WHERE study_id=? AND idempotency_key=?", (study_id, key)).fetchone()
            if existing:
                if existing["request_digest"] != request_digest:
                    raise Fault(409, "IDEMPOTENCY_CONFLICT", "The key is bound to a different request")
                return self.run_record(existing), False
            study = self.study(study_id, db)
            preflight = db.execute("SELECT * FROM preflights WHERE id=? AND study_id=?", (preflight_id, study_id)).fetchone()
            if preflight is None or preflight["expires"] <= datetime.now(UTC).timestamp():
                raise Fault(409, "STALE_PREFLIGHT", "Run preflight again before starting")
            snapshot = json.loads(preflight["snapshot"])
            if study != snapshot["study"] or revision_for(study["mode"], study["design"]["engine"]) != snapshot["engine_revision"]:
                raise Fault(409, "STALE_PREFLIGHT", "The study revision or execution engine changed")
            if budget < preflight["expected"]:
                raise Fault(422, "BUDGET_TOO_LOW", "The budget is lower than the preflight estimate")
            busy = db.execute("SELECT COUNT(*) FROM runs WHERE status IN ('queued','running','cancelling')").fetchone()[0]
            if busy >= 8:
                raise Fault(429, "QUEUE_FULL", "Too many active runs", retryable=True)
            run_id, now = id_for("run"), utcnow()
            db.execute("""INSERT INTO runs (id, study_id, status, snapshot_id, snapshot, expected_units,
                created_at, updated_at, idempotency_key, request_digest) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                       (run_id, study_id, "queued", preflight["digest"], preflight["snapshot"],
                        preflight["expected"], now, now, key, request_digest))
            row = self.run_row(run_id, db)
            self.record_status(db, row)
            return self.run_record(row), True

    def run_row(self, run_id, db):
        row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise Fault(404, "RUN_NOT_FOUND", "Run not found")
        return row

    def run_record(self, row):
        values = {k: row[k] for k in RunRecord.model_fields if k != "report_url"}
        if row["report"] is not None:
            values["report_url"] = f"/v1/runs/{row['id']}/report"
        return RunRecord.model_validate(values)

    def run(self, run_id):
        with self.connect() as db:
            return self.run_record(self.run_row(run_id, db))

    def study_runs(self, study_id):
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM runs WHERE study_id=? ORDER BY created_at DESC, id DESC LIMIT 50",
                (study_id,),
            ).fetchall()
            return [self.run_record(row) for row in rows]

    def claim(self, run_id):
        with self.connect(write=True) as db:
            row = self.run_row(run_id, db)
            if row["status"] != "queued":
                return None
            self.transition(db, run_id, "running")
            return json.loads(row["snapshot"])

    def recover(self):
        with self.connect(write=True) as db:
            for row in db.execute("SELECT id, status FROM runs WHERE status IN ('running','cancelling')").fetchall():
                if row["status"] == "running":
                    self.transition(db, row["id"], "failed", error_code="WORKER_INTERRUPTED")
                else:
                    self.transition(db, row["id"], "cancelled")
            return [row[0] for row in db.execute("SELECT id FROM runs WHERE status='queued' ORDER BY created_at")]

    def write_responses(self, run_id, rows, credits):
        with self.connect(write=True) as db:
            run = self.run_row(run_id, db)
            db.executemany("INSERT INTO responses VALUES (?, ?, ?, ?, ?)",
                           [(run_id, index, row.segment_id, row.item_id, row.model_dump_json())
                            for index, row in enumerate(rows, run["completed_units"] + 1)])
            db.execute("""UPDATE runs SET completed_units=completed_units+?, used_credits=used_credits+?,
                updated_at=? WHERE id=?""", (len(rows), credits, utcnow(), run_id))
            return run["status"] == "cancelling"

    def list_responses(self, run_id, cursor, size, segment_id=None, item_id=None):
        where, args = ["run_id=?", "idx>?"], [run_id, cursor]
        for column, value in (("segment_id", segment_id), ("item_id", item_id)):
            if value is not None:
                where.append(f"{column}=?")
                args.append(value)
        with self.connect() as db:
            run = self.run_row(run_id, db)
            if run["status"] not in TERMINAL:
                raise Fault(409, "RUN_NOT_READY", "Wait for the run to finish before paging through responses")
            rows = db.execute(f"SELECT idx, body FROM responses WHERE {' AND '.join(where)} ORDER BY idx LIMIT ?",
                              (*args, size + 1)).fetchall()
        return {"items": [json.loads(row["body"]) for row in rows[:size]],
                "next_cursor": rows[size - 1]["idx"] if len(rows) > size else None}

    def finish(self, run_id, status, report=None, error_code=None):
        with self.connect(write=True) as db:
            row = self.run_row(run_id, db)
            if row["status"] == "cancelling":
                status, report, error_code = "cancelled", None, None
            elif row["status"] != "running":
                return
            self.transition(db, run_id, status, report=report, error_code=error_code)

    def cancel(self, run_id):
        with self.connect(write=True) as db:
            row = self.run_row(run_id, db)
            if new := {"queued": "cancelled", "running": "cancelling"}.get(row["status"]):
                row = self.transition(db, run_id, new)
            return self.run_record(row)

    def transition(self, db, run_id, status, *, report=None, error_code=None):
        db.execute("UPDATE runs SET status=?, report=?, error_code=?, updated_at=? WHERE id=?",
                   (status, report.model_dump_json() if report else None, error_code, utcnow(), run_id))
        row = self.run_row(run_id, db)
        self.record_status(db, row)
        return row

    def record_status(self, db, row):
        snapshot = json.loads(row["snapshot"])
        run_id = row["id"]
        self.append_event(db, run_id, "status", {
            "status": row["status"], "completed_units": row["completed_units"],
            "expected_units": row["expected_units"], "error_code": row["error_code"],
            "external_ref": snapshot["study"].get("external_ref"),
            "report_url": f"/v1/runs/{run_id}/report" if row["report"] is not None else None,
        })

    @staticmethod
    def event_record(row):
        return {"sequence": row["sequence"], "kind": row["kind"], "created_at": row["created_at"],
                "data": json.loads(row["body"])}

    def append_event(self, db, run_id, kind, data, key=None, fingerprint=None):
        cursor = db.execute("""
            INSERT INTO run_events (run_id, kind, created_at, body, idempotency_key, request_digest)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (run_id, kind, utcnow(), canonical(data), key, fingerprint))
        return self.event_record(db.execute("SELECT * FROM run_events WHERE sequence=?", (cursor.lastrowid,)).fetchone())

    def events(self, run_id, cursor, limit):
        with self.connect() as db:
            self.run_row(run_id, db)
            rows = db.execute("""
                SELECT * FROM run_events WHERE run_id=? AND sequence>? ORDER BY sequence LIMIT ?
            """, (run_id, cursor, limit + 1)).fetchall()
        items = [self.event_record(row) for row in rows[:limit]]
        return {"run_id": run_id, "items": items, "cursor": items[-1]["sequence"] if items else cursor,
                "has_more": len(rows) > limit}

    def replay_event(self, db, run_id, kind, key, fingerprint):
        row = db.execute("SELECT * FROM run_events WHERE run_id=? AND kind=? AND idempotency_key=?",
                         (run_id, kind, key)).fetchone()
        if row is None:
            return None
        if row["request_digest"] != fingerprint:
            raise Fault(409, "IDEMPOTENCY_CONFLICT", "The event key is bound to a different request")
        return self.event_record(row)

    def feedback(self, run_id, key, body, fingerprint):
        with self.connect(write=True) as db:
            row = self.run_row(run_id, db)
            if event := self.replay_event(db, run_id, "host_feedback", key, fingerprint):
                return event
            if row["status"] not in TERMINAL:
                raise Fault(409, "RUN_NOT_READY", "Submit host feedback after the run finishes")
            return self.append_event(db, run_id, "host_feedback", body, key, fingerprint)

    def evolve(self, asset_id, version, key, body, fingerprint):
        run_id = body.source_run_id
        with self.connect(write=True) as db:
            run = self.run_row(run_id, db)
            snapshot = json.loads(run["snapshot"])
            if snapshot["study"]["population_ref"] != {"id": asset_id, "version": version}:
                raise Fault(409, "POPULATION_VERSION_MISMATCH", "The source run used another population version")
            if event := self.replay_event(db, run_id, "population_evolved", key, fingerprint):
                return event["data"]
            if run["status"] not in {"succeeded", "partially_succeeded"}:
                raise Fault(409, "RUN_NOT_READY", "Evolution requires a run with usable responses")
            repeat = db.execute("""
                SELECT 1 FROM run_events WHERE run_id=? AND kind='population_evolved'
            """, (run_id,)).fetchone()
            if repeat:
                raise Fault(409, "EVOLUTION_ALREADY_PUBLISHED", "This source run already published an evolution")
            latest = db.execute("SELECT MAX(version) FROM assets WHERE kind='populations' AND id=?",
                                (asset_id,)).fetchone()[0]
            if latest != version:
                raise Fault(409, "POPULATION_VERSION_CHANGED", "Use a run from the latest population version")
            answered = set()
            for response in db.execute("SELECT body FROM responses WHERE run_id=?", (run_id,)):
                item = json.loads(response["body"])
                if item["status"] == "answered":
                    answered.add(item["sample_id"])
            experiences = body.experiences
            if body.record_observed_exposure:
                title = snapshot["study"]["title"]
                experiences = [
                    Experience(sample_id=sample_id, description=f"Participated in synthetic study: {title}")
                    for sample_id in sorted(answered)
                ]
            if any(experience.sample_id not in answered for experience in experiences):
                raise Fault(422, "SAMPLE_NOT_OBSERVED", "Every sample needs a valid answer in the source run")
            population = Population.model_validate(snapshot["population"])
            for experience in experiences:
                state = population.individual_states.setdefault(experience.sample_id, IndividualState())
                if len(state.experiences) >= 12:
                    raise Fault(422, "EXPERIENCE_LIMIT", "Each individual can retain up to 12 experiences")
                state.experiences.append(experience.description)
                for name, change in experience.preference_delta.items():
                    state.preference_offsets[name] = max(-3, min(3, state.preference_offsets.get(name, 0) + change))
                if len(state.preference_offsets) > 24:
                    raise Fault(422, "PREFERENCE_LIMIT", "Each individual can track up to 24 preference offsets")
            if len(population.individual_states) > 200:
                raise Fault(422, "INDIVIDUAL_STATE_LIMIT", "A population version can retain up to 200 individual states")
            new_version = version + 1
            db.execute("INSERT INTO assets VALUES ('populations', ?, ?, ?)",
                       (asset_id, new_version, canonical(population.model_dump(mode="json"))))
            result = {"population_ref": {"id": asset_id, "version": new_version},
                      "parent_version": version, "source_run_id": run_id,
                      "external_ref": body.external_ref.model_dump(mode="json"),
                      "changed_sample_ids": [experience.sample_id for experience in experiences],
                      "simulation_only": True}
            self.append_event(db, run_id, "population_evolved", result, key, fingerprint)
            return result

    def report(self, run_id):
        with self.connect() as db:
            row = self.run_row(run_id, db)
            if row["report"] is None:
                raise Fault(409, "REPORT_UNAVAILABLE", f"No report is available in state {row['status']}")
            return json.loads(row["report"])
