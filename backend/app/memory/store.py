"""Postgres owns all durable state. Redis caches versioned event lists only."""

import hashlib
import json
import re
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import redis
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.exceptions import RepoPilotError, ResourceNotFound
from app.graph.state import WorkflowState
from app.memory.config import MemoryConfig


class StorageError(RepoPilotError):
    status = 503
    code = "STORAGE_UNAVAILABLE"
    public_message = "Check Phase 7 configuration, PostgreSQL and migrations."


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def terms(issue: str) -> list[str]:
    stop = {
        "the",
        "and",
        "for",
        "fix",
        "from",
        "return",
        "this",
        "that",
        "with",
        "when",
        "does",
        "not",
        "should",
        "instead",
        "what",
        "why",
        "how",
        "issue",
        "bug",
    }
    return sorted({digest(w) for w in re.findall(r"[a-z0-9]{3,}", issue.lower()) if w not in stop})[
        :40
    ]


def scope_for(source: str, demo: bool = False) -> str:
    return "demo" if demo else digest("repository:" + source)


def lesson_paths(state: WorkflowState) -> list[str]:
    if (
        state.get("status") != "proposal_ready"
        or not state.get("review", {}).get("approved")
        or not state.get("tests_executed")
        or state.get("execution", {}).get("baseline") != "failed"
        or state.get("execution", {}).get("candidate") != "passed"
        or state.get("execution", {}).get("suite", "passed") != "passed"
    ):
        return []
    edited = {item["source_id"] for item in state["proposal"]["edits"]}
    return sorted(
        {
            e["file_path"]
            for e in state["evidence"]
            if e["id"] in edited and len(e["file_path"]) <= 200
        }
    )[:4]


class Store:
    def __init__(self, cfg: MemoryConfig):
        if not cfg.database_url:
            raise StorageError()
        self.dsn = cfg.database_url.get_secret_value()
        self.cache = None
        if cfg.redis_url:
            try:
                self.cache = redis.Redis.from_url(
                    cfg.redis_url.get_secret_value(),
                    socket_timeout=0.5,
                    socket_connect_timeout=0.5,
                    decode_responses=True,
                    retry=redis.retry.Retry(redis.backoff.NoBackoff(), 0),
                )
            except ValueError:
                pass

    @contextmanager
    def connection(self):
        try:
            with psycopg.connect(
                self.dsn,
                row_factory=dict_row,
                connect_timeout=4,
                options="-c statement_timeout=5000",
            ) as db:
                yield db
        except psycopg.Error as exc:
            raise StorageError() from exc

    def migrate(self):
        with self.connection() as db:
            db.execute("SELECT pg_advisory_xact_lock(7120701)")
            db.execute("CREATE SCHEMA IF NOT EXISTS rp7")
            db.execute(
                "CREATE TABLE IF NOT EXISTS rp7.migrations(version int PRIMARY KEY, checksum text NOT NULL)"
            )
            for file in sorted(Path(__file__).parent.glob("[0-9][0-9][0-9].sql")):
                version = int(file.stem)
                sql = file.read_text()
                row = db.execute(
                    "SELECT checksum FROM rp7.migrations WHERE version=%s", (version,)
                ).fetchone()
                if row:
                    if row["checksum"] != digest(sql):
                        raise StorageError()
                    continue
                db.execute(sql)
                db.execute("INSERT INTO rp7.migrations VALUES (%s,%s)", (version, digest(sql)))

    def health(self):
        with self.connection() as db:
            db.execute("SELECT id FROM rp7.runs LIMIT 0")
            version = db.execute("SELECT max(version) AS v FROM rp7.migrations").fetchone()["v"]
        try:
            ok = bool(self.cache and self.cache.ping())
        except redis.RedisError:
            ok = False
        return {"postgres": "ready", "schema": version, "redis": "ready" if ok else "degraded"}

    def begin(self, scope: str, commit: str, sandbox: bool, recalled: int) -> UUID:
        run_id = uuid4()
        with self.connection() as db:
            db.execute(
                """INSERT INTO rp7.runs(id,scope,commit_sha,sandbox,recalled,status)
                VALUES (%s,%s,%s,%s,%s,'running')""",
                (run_id, scope, commit, sandbox, recalled),
            )
        return run_id

    def event(self, run_id: UUID, agent: str, state: WorkflowState):
        outcome = (
            "error"
            if state.get("status") == "failed"
            else "repair"
            if state.get("feedback")
            else "ok"
        )
        attempt = state["attempts"]
        with self.connection() as db:
            row = db.execute(
                """UPDATE rp7.runs SET revision=revision+1,updated_at=now(),attempts=%s
            WHERE id=%s AND status='running' RETURNING revision""",
                (attempt, run_id),
            ).fetchone()
            if not row:
                raise StorageError()
            db.execute(
                "INSERT INTO rp7.events(run_id,seq,agent,attempt,outcome,execution) VALUES (%s,%s,%s,%s,%s,%s)",
                (
                    run_id,
                    row["revision"],
                    agent,
                    attempt,
                    outcome,
                    Jsonb(state.get("execution", {}) if agent == "testing" else {}),
                ),
            )

    def finish(self, run_id: UUID, state: WorkflowState):
        with self.connection() as db:
            row = db.execute(
                """UPDATE rp7.runs SET status=%s,attempts=greatest(attempts,%s),finished_at=now(),updated_at=now(),
                error_code=%s WHERE id=%s AND status='running' RETURNING scope""",
                (state["status"], state.get("attempts", 0), state.get("error"), run_id),
            ).fetchone()
            if not row:
                raise StorageError()
            paths = lesson_paths(state)
            if paths and (tokens := terms(state["issue"])):
                db.execute(
                    "INSERT INTO rp7.lessons(run_id,scope,terms,paths) VALUES (%s,%s,%s,%s)",
                    (run_id, row["scope"], tokens, paths),
                )

    def recall(self, scope: str, issue: str) -> list[dict]:
        tokens = terms(issue)
        with self.connection() as db:
            return db.execute(
                """SELECT l.paths,r.commit_sha,r.attempts FROM rp7.lessons l
                JOIN rp7.runs r ON l.run_id=r.id WHERE l.scope=%s AND l.terms && %s::text[]
                AND l.created_at>now()-interval '30 days'
                ORDER BY (SELECT count(*) FROM unnest(l.terms) t WHERE t=ANY(%s::text[])) DESC,
                l.created_at DESC LIMIT 3""",
                (scope, tokens, tokens),
            ).fetchall()

    def recent(self, limit: int = 10, offset: int = 0):
        with self.connection() as db:
            return db.execute(
                "SELECT * FROM rp7.runs ORDER BY started_at DESC,id LIMIT %s OFFSET %s",
                (limit, offset),
            ).fetchall()

    def detail(self, run_id: UUID):
        with self.connection() as db:
            row = db.execute("SELECT * FROM rp7.runs WHERE id=%s FOR SHARE", (run_id,)).fetchone()
            if not row:
                raise ResourceNotFound()
            key = f"rp7:events:{run_id}:{row['revision']}"
            if self.cache:
                try:
                    raw = self.cache.get(key)
                    if isinstance(raw, (str, bytes)) and raw:
                        events = json.loads(raw)
                        if isinstance(events, list) and len(events) == row["revision"]:
                            return {**row, "events": events, "cache": "hit"}
                except (redis.RedisError, ValueError, UnicodeError):
                    pass
            events = db.execute(
                "SELECT * FROM rp7.events WHERE run_id=%s ORDER BY seq", (run_id,)
            ).fetchall()
            if self.cache:
                try:
                    self.cache.setex(key, 120, json.dumps(events, default=str))
                except redis.RedisError:
                    pass
            return {**row, "events": json.loads(json.dumps(events, default=str)), "cache": "miss"}

    def delete(self, run_id: UUID):
        with self.connection() as db:
            return db.execute(
                "DELETE FROM rp7.runs WHERE id=%s AND status!='running'", (run_id,)
            ).rowcount

    def prune(self, days: int):
        if days < 1:
            raise ValueError("Minimum one day")
        with self.connection() as db:
            return db.execute(
                "DELETE FROM rp7.runs WHERE finished_at < now()-make_interval(days=>%s)", (days,)
            ).rowcount

    def recover(self):
        with self.connection() as db:
            return db.execute("""UPDATE rp7.runs SET status='interrupted',finished_at=now(),updated_at=now()
                 WHERE status='running' AND updated_at<now()-interval '1 hour'""").rowcount
