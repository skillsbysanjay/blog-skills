"""SQLite storage for a single local delivery server and its worker thread."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Any, Literal

from server.delivery_core import ReviewBaseline

MAX_JOBS = 6
JOB_TTL = 30 * 60
MAX_FAILED_ATTEMPTS = 3
DOWNLOADABLE_STATUSES = {"verified", "media_ready", "performance_report_ready", "platform_draft_ready"}


def token_digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


@dataclass(frozen=True)
class Job:
    report: dict[str, Any]
    expires_at: float | None
    archive: bytes | None


class JobStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    @contextmanager
    def transaction(self, *, write: bool = False):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            if write:
                conn.execute("PRAGMA secure_delete = ON")
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def server_session(self):
        # Hold a kernel lock for the whole server lifetime. The OS releases it
        # after a crash, so the next server can safely reconcile unfinished jobs.
        with self.path.with_suffix(self.path.suffix + ".lock").open("a+b") as lockfile:
            if lockfile.tell() == 0:
                lockfile.write(b"\0")
                lockfile.flush()
            lockfile.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.initialize()
            yield

    def initialize(self) -> None:
        now = time.time()
        interrupted = json.dumps({
            "schema_version": 1, "status": "interrupted", "gates": [],
            "message": "The server restarted before delivery finished. Start a new attempt.",
        })
        with self.transaction(write=True) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS delivery_jobs (
                    id TEXT PRIMARY KEY,
                    capability BLOB NOT NULL,
                    expires_at REAL,
                    report TEXT NOT NULL,
                    archive BLOB
                )
            """)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(delivery_jobs)")}
            if "owner" not in columns:
                conn.execute("ALTER TABLE delivery_jobs ADD COLUMN owner TEXT NOT NULL DEFAULT 'local'")
            if "idempotency_digest" not in columns:
                conn.execute("ALTER TABLE delivery_jobs ADD COLUMN idempotency_digest BLOB")
                conn.execute("ALTER TABLE delivery_jobs ADD COLUMN request_digest BLOB")
            if "series_id" not in columns:
                conn.execute("ALTER TABLE delivery_jobs ADD COLUMN series_id TEXT")
                conn.execute("ALTER TABLE delivery_jobs ADD COLUMN parent_job_id TEXT")
            if "review_baseline" not in columns:
                conn.execute("ALTER TABLE delivery_jobs ADD COLUMN review_baseline TEXT")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS delivery_series (
                    id TEXT PRIMARY KEY,
                    head_job_id TEXT NOT NULL,
                    failed_attempts INTEGER NOT NULL DEFAULT 0
                )
            """)
            # Old standalone jobs each start a separate draft series.
            conn.execute("""
                INSERT OR IGNORE INTO delivery_series (id, head_job_id, failed_attempts)
                SELECT id, id, CASE WHEN json_extract(report, '$.status') = 'blocked' THEN 1 ELSE 0 END
                FROM delivery_jobs WHERE series_id IS NULL
            """)
            conn.execute("UPDATE delivery_jobs SET series_id = id WHERE series_id IS NULL")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS unique_job_retry "
                         "ON delivery_jobs(idempotency_digest) WHERE idempotency_digest IS NOT NULL")
            self._prune(conn, now)
            media_interrupted = json.dumps({"status": "media_failed", "job_kind": "media",
                                            "message": "The server restarted. Review the attempted media run before approving a new one."})
            performance_interrupted = json.dumps({"status": "performance_report_failed", "job_kind": "performance_report",
                                                  "message": "The server restarted before the report finished. Start a new attempt."})
            conn.execute(
                "UPDATE delivery_jobs SET expires_at = ?, report = CASE json_extract(report, '$.job_kind') "
                "WHEN 'media' THEN ? WHEN 'performance_report' THEN ? ELSE ? END WHERE expires_at IS NULL",
                (now + JOB_TTL, media_interrupted, performance_interrupted, interrupted),
            )

    def _prune(self, conn: sqlite3.Connection, now: float) -> None:
        conn.execute("DELETE FROM delivery_jobs WHERE expires_at <= ?", (now,))
        conn.execute("DELETE FROM delivery_series WHERE NOT EXISTS "
                     "(SELECT 1 FROM delivery_jobs WHERE delivery_jobs.series_id = delivery_series.id)")

    def prune_expired(self) -> None:
        with self.transaction(write=True) as conn:
            self._prune(conn, time.time())

    def _find_retry(
        self, conn: sqlite3.Connection, owner: str, retry: tuple[bytes, bytes],
    ) -> tuple[str, str | None] | None:
        retry_key, request_hash = retry
        previous = conn.execute(
            "SELECT id, request_digest FROM delivery_jobs WHERE idempotency_digest = ? AND owner = ? "
            "AND (expires_at IS NULL OR expires_at > ?)",
            (retry_key, owner, time.time()),
        ).fetchone()
        if previous is None:
            return None
        if not hmac.compare_digest(previous["request_digest"], request_hash):
            return "conflict", None
        return "replayed", previous["id"]

    def find_retry(self, owner: str, retry: tuple[bytes, bytes]) -> tuple[str, str | None] | None:
        with self.transaction() as conn:
            return self._find_retry(conn, owner, retry)

    def reserve(
        self, job_id: str, token: str, retry: tuple[bytes, bytes] | None = None, *, owner: str = "local",
        repair_of: tuple[str, str] | None = None, kind: Literal["article", "media", "performance_report"] = "article",
        baseline_of: tuple[str, str] | None = None,
    ) -> tuple[str, str | None]:
        with self.transaction(write=True) as conn:
            self._prune(conn, time.time())
            retry_key, request_hash = retry if retry is not None else (None, None)
            if retry is not None:
                previous = self._find_retry(conn, owner, retry)
                if previous is not None:
                    return previous

            parent_id = None
            series_id = job_id
            baseline_json = None
            if repair_of is not None:
                parent_id, parent_token = repair_of
                parent = conn.execute(
                    "SELECT capability, series_id, report, head_job_id, failed_attempts, review_baseline "
                    "FROM delivery_jobs JOIN delivery_series ON delivery_jobs.series_id = delivery_series.id "
                    "WHERE delivery_jobs.id = ? AND owner = ?",
                    (parent_id, owner),
                ).fetchone()
                if parent is None or not hmac.compare_digest(parent["capability"], token_digest(parent_token)):
                    return "not_found", None
                if parent["head_job_id"] != parent_id or json.loads(parent["report"])["status"] not in {
                    "blocked", "interrupted",
                }:
                    return "not_repairable", None
                if parent["failed_attempts"] >= MAX_FAILED_ATTEMPTS:
                    return "repair_limit", None
                series_id = parent["series_id"]
                baseline_json = parent["review_baseline"]
            elif baseline_of is not None:
                baseline_id, baseline_token = baseline_of
                row = conn.execute("SELECT capability, report FROM delivery_jobs WHERE id = ? AND owner = ?",
                                   (baseline_id, owner)).fetchone()
                if row is None or not hmac.compare_digest(row["capability"], token_digest(baseline_token)):
                    return "not_found", None
                baseline = ReviewBaseline.from_verified(json.loads(row["report"]))
                if baseline is None:
                    return "baseline_unavailable", None
                baseline_json = baseline.model_dump_json()

            if conn.execute("SELECT 1 FROM delivery_jobs WHERE expires_at IS NULL").fetchone():
                return "running_job", None
            if conn.execute("SELECT count(*) FROM delivery_jobs").fetchone()[0] >= MAX_JOBS:
                return "full", None
            if parent_id is None:
                conn.execute("INSERT INTO delivery_series (id, head_job_id) VALUES (?, ?)", (series_id, job_id))
            else:
                conn.execute("UPDATE delivery_series SET head_job_id = ? WHERE id = ?", (job_id, series_id))
            report = {"status": "running"}
            if kind != "article":
                report["job_kind"] = kind
            conn.execute(
                "INSERT INTO delivery_jobs "
                "(id, capability, report, idempotency_digest, request_digest, owner, series_id, parent_job_id, review_baseline) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, token_digest(token), json.dumps(report),
                 retry_key, request_hash, owner,
                 series_id, parent_id, baseline_json),
            )
        return "reserved", job_id

    def review_baseline(self, job_id: str) -> ReviewBaseline | None:
        with self.transaction() as conn:
            value = conn.execute("SELECT review_baseline FROM delivery_jobs WHERE id = ?", (job_id,)).fetchone()[0]
        return ReviewBaseline.model_validate_json(value) if value is not None else None

    def delete_reservation(self, job_id: str) -> None:
        with self.transaction(write=True) as conn:
            job = conn.execute("SELECT series_id, parent_job_id FROM delivery_jobs "
                               "WHERE id = ? AND expires_at IS NULL", (job_id,)).fetchone()
            if job is None:
                return
            if job["parent_job_id"] is not None:
                conn.execute("UPDATE delivery_series SET head_job_id = ? WHERE id = ?",
                             (job["parent_job_id"], job["series_id"]))
            conn.execute("DELETE FROM delivery_jobs WHERE id = ? AND expires_at IS NULL", (job_id,))
            self._prune(conn, time.time())

    def save_completed_archive(
        self, job_id: str, token: str, report: dict, expiration: float, archive: bytes, *,
        owner: str, retry: tuple[bytes, bytes] | None,
    ) -> tuple[str, str | None]:
        """Store an already prepared archive without reserving a worker slot."""
        with self.transaction(write=True) as conn:
            self._prune(conn, time.time())
            if retry is not None:
                previous = self._find_retry(conn, owner, retry)
                if previous is not None:
                    return previous
            if conn.execute("SELECT count(*) FROM delivery_jobs").fetchone()[0] >= MAX_JOBS:
                return "full", None
            retry_key, request_hash = retry if retry is not None else (None, None)
            conn.execute("INSERT INTO delivery_series (id, head_job_id) VALUES (?, ?)", (job_id, job_id))
            conn.execute(
                "INSERT INTO delivery_jobs "
                "(id, capability, expires_at, report, archive, idempotency_digest, request_digest, owner, series_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, token_digest(token), expiration, json.dumps(report), archive,
                 retry_key, request_hash, owner, job_id),
            )
        return "saved", job_id

    def finish(self, job_id: str, report: dict, expiration: float, archive: bytes | None) -> None:
        with self.transaction(write=True) as conn:
            updated = conn.execute(
                "UPDATE delivery_jobs SET report = ?, expires_at = ?, archive = ? "
                "WHERE id = ? AND expires_at IS NULL",
                (json.dumps(report), expiration, archive, job_id),
            )
            if updated.rowcount and report["status"] == "blocked":
                conn.execute("UPDATE delivery_series SET failed_attempts = failed_attempts + 1 "
                             "WHERE id = (SELECT series_id FROM delivery_jobs WHERE id = ?)", (job_id,))

    def lookup(self, job_id: str, token: str, *, owner: str = "local", include_archive: bool = False) -> Job | None:
        return self._lookup(job_id, token_digest(token), include_archive, owner)

    def lookup_signed_artifact(self, job_id: str) -> Job | None:
        """Read a verified artifact after the HTTP layer validates its download grant."""
        return self._lookup(job_id, None, True, None)

    def _lookup(
        self, job_id: str, capability: bytes | None, include_archive: bool, owner: str | None,
    ) -> Job | None:
        with self.transaction() as conn:
            conn.execute("BEGIN")
            row = conn.execute(
                "SELECT capability, expires_at, report, owner, series_id, head_job_id, failed_attempts "
                "FROM delivery_jobs JOIN delivery_series ON delivery_jobs.series_id = delivery_series.id "
                "WHERE delivery_jobs.id = ? AND (expires_at IS NULL OR expires_at > ?)",
                (job_id, time.time()),
            ).fetchone()
            if row is None or (owner is not None and row["owner"] != owner):
                return None
            if capability is not None and not hmac.compare_digest(row["capability"], capability):
                return None
            report = json.loads(row["report"])
            if report.get("job_kind", "article") == "article":
                report["draft_id"] = row["series_id"]
                report["repair"] = {
                    "failed_attempts": row["failed_attempts"],
                    "failure_limit": MAX_FAILED_ATTEMPTS,
                    "available": row["head_job_id"] == job_id and report["status"] in {"blocked", "interrupted"}
                    and row["failed_attempts"] < MAX_FAILED_ATTEMPTS,
                }
            archive = None
            if include_archive and report["status"] in DOWNLOADABLE_STATUSES:
                archive = conn.execute("SELECT archive FROM delivery_jobs WHERE id = ?", (job_id,)).fetchone()[0]
            return Job(report, row["expires_at"], archive)


    def delete(self, job_id: str, token: str, *, owner: str = "local") -> str:
        with self.transaction(write=True) as conn:
            row = conn.execute(
                "SELECT capability, expires_at FROM delivery_jobs WHERE owner = ? "
                "AND id = ? AND (expires_at IS NULL OR expires_at > ?)",
                (owner, job_id, time.time()),
            ).fetchone()
            if row is None or not hmac.compare_digest(row["capability"], token_digest(token)):
                return "not_found"
            if row["expires_at"] is None:
                return "running"
            conn.execute("DELETE FROM delivery_jobs WHERE id = ?", (job_id,))
            self._prune(conn, time.time())
        return "deleted"

    def counts(self) -> dict[str, int]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT json_extract(report, '$.status') AS status, count(*) AS total "
                "FROM delivery_jobs WHERE expires_at IS NULL OR expires_at > ? GROUP BY status",
                (time.time(),),
            )
            reported = {row["status"]: row["total"] for row in rows}
        return {**dict.fromkeys(("running", "verified", "blocked", "interrupted"), 0), **reported}
