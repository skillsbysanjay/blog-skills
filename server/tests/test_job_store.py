"""Storage behavior that must hold across server sessions."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import sqlite3
from threading import Event
import time

import pytest
from starlette.testclient import TestClient

from server import mcp_delivery
from server.job_store import MAX_JOBS, JobStore


def test_completed_bundle_survives_restart_and_interrupted_job_stays_blocked(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    store = JobStore(path)
    with store.server_session():
        assert store.reserve("done", "private-token", (b"retry", b"original")) == ("reserved", "done")
        store.finish("done", {"status": "verified"}, time.time() + 90, b"verified archive")
        assert store.reserve("interrupted", "second-token")[0] == "reserved"
        with pytest.raises(OSError), JobStore(path).server_session():
            pytest.fail("A second server acquired the worker lock")

    restarted = JobStore(path)
    with restarted.server_session():
        assert restarted.reserve("distinct", "new-token", (b"retry", b"original")) == ("replayed", "done")
        assert restarted.reserve("distinct", "new-token", (b"retry", b"changed")) == ("conflict", None)
        report = restarted.lookup("done", "private-token")
        assert report.report["status"] == "verified" and report.archive is None
        assert restarted.lookup("done", "private-token", include_archive=True).archive == b"verified archive"
        assert restarted.lookup("done", "second-token", include_archive=True) is None

        job = restarted.lookup("interrupted", "second-token", include_archive=True)
        assert job.report["status"] == "interrupted" and job.archive is None
        restarted.finish("interrupted", {"status": "verified"}, time.time() + 90, b"stale write")
        assert restarted.lookup("interrupted", "second-token").report["status"] == "interrupted"
        assert restarted.reserve("replacement", "new-token")[0] == "reserved"
        assert restarted.delete("replacement", "new-token") == "running"
        assert restarted.counts() == {"running": 1, "blocked": 0, "interrupted": 1, "verified": 1}
        assert restarted.delete("done", "second-token") == "not_found"
        assert restarted.delete("done", "private-token") == "deleted"
        assert restarted.lookup("done", "private-token", include_archive=True) is None


def test_atomic_platform_export_retries_and_capacity_while_worker_is_running(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    ready = {"status": "platform_draft_ready", "job_kind": "platform_draft"}
    expiration = time.time() + 120

    def save(job_id, retry=None):
        return store.save_completed_archive(job_id, job_id, ready, expiration, b"draft zip", owner="local", retry=retry)

    with store.server_session():
        assert store.reserve("active", "active") == ("reserved", "active")
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda job_id: save(job_id, (b"key", b"request")), ("first", "second")))
        assert {status for status, _ in outcomes} == {"saved", "replayed"}
        assert len({job_id for _, job_id in outcomes}) == 1
        for index in range(MAX_JOBS - 2):
            assert save(f"archive-{index}")[0] == "saved"
        assert save("overflow") == ("full", None)
        assert save("repeat", (b"key", b"request"))[0] == "replayed"
        assert store.counts()["running"] == 1
        assert store.counts()["platform_draft_ready"] == MAX_JOBS - 1


def test_worker_admission_is_atomic_and_expired_jobs_are_unavailable(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    with store.server_session():
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda id_: store.reserve(id_, "job-token")[0], ("a", "b", "c", "d")))
        assert sorted(results) == ["reserved", "running_job", "running_job", "running_job"]
        winner = ("a", "b", "c", "d")[results.index("reserved")]
        store.finish(winner, {"status": "verified"}, time.time() - 1, b"expired archive")
        assert store.lookup(winner, "job-token", include_archive=True) is None
        assert store.reserve("new", "new-token")[0] == "reserved"


def test_idle_server_retries_archive_cleanup_and_preserves_active_jobs(tmp_path, monkeypatch):
    path = tmp_path / "jobs.sqlite3"
    store = JobStore(path)
    app = mcp_delivery.create_app(("unused-reviewer",), "test-token" * 4, 8765, path)
    simulate_busy = Event()
    busy_attempted = Event()
    prune_expired = JobStore.prune_expired

    def prune_after_busy(job_store):
        if not simulate_busy.is_set():
            return
        if not busy_attempted.is_set():
            busy_attempted.set()
            raise sqlite3.OperationalError("database is locked")
        prune_expired(job_store)

    monkeypatch.setattr(mcp_delivery, "JOB_PRUNE_INTERVAL_SECONDS", 0.02)
    monkeypatch.setattr(JobStore, "prune_expired", prune_after_busy)

    with TestClient(app):
        for job_id in ("expired", "fresh"):
            assert store.reserve(job_id, "job-token") == ("reserved", job_id)
            store.finish(job_id, {"status": "verified"}, time.time() + 90, b"stored archive")
        assert store.reserve("running", "job-token") == ("reserved", "running")
        with store.transaction(write=True) as conn:
            assert conn.execute("SELECT archive FROM delivery_jobs WHERE id = 'expired'").fetchone()[0] == b"stored archive"
            conn.execute("UPDATE delivery_jobs SET expires_at = ? WHERE id = 'expired'", (time.time() - 1,))
        simulate_busy.set()

        deadline = time.monotonic() + 5
        while True:
            with store.transaction() as conn:
                jobs = {row["id"]: row["archive"] for row in conn.execute("SELECT id, archive FROM delivery_jobs")}
                series = {row["id"] for row in conn.execute("SELECT id FROM delivery_series")}
            if "expired" not in jobs or time.monotonic() >= deadline:
                break
            time.sleep(0.02)

        assert busy_attempted.is_set()
        assert jobs == {"fresh": b"stored archive", "running": None}
        assert series == {"fresh", "running"}


def test_interrupted_report_keeps_its_kind_without_a_repair_budget(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    with store.server_session():
        assert store.reserve("report", "private-token", kind="performance_report")[0] == "reserved"
    with store.server_session():
        job = store.lookup("report", "private-token", include_archive=True)
        assert job.report["status"] == "performance_report_failed"
        assert job.report["job_kind"] == "performance_report"
        assert "repair" not in job.report and job.archive is None
        assert store.reserve("article", "secret", repair_of=("report", "private-token"))[0] == "not_repairable"


def test_repairs_keep_the_same_failure_budget_across_restarts_and_deletion(tmp_path):
    db = tmp_path / "jobs.sqlite3"
    store = JobStore(db)
    expiry = time.time() + 90
    with store.server_session():
        assert store.reserve("original", "secret", owner="editor")[0] == "reserved"
        store.finish("original", {"status": "blocked"}, expiry, None)
        parent = ("original", "secret")
        assert store.reserve("denied", "pass", repair_of=parent, owner="another-editor")[0] == "not_found"
        assert store.reserve("interrupted", "second", repair_of=parent, owner="editor")[0] == "reserved"

    restarted = JobStore(db)
    with restarted.server_session():
        recovered = restarted.lookup("interrupted", "second", owner="editor").report
        assert recovered["status"] == "interrupted"
        assert recovered["repair"] == {"failed_attempts": 1, "failure_limit": 3, "available": True}
        assert restarted.reserve("parallel", "bad", repair_of=parent, owner="editor")[0] == "not_repairable"
        assert restarted.delete("original", "secret", owner="editor") == "deleted"

        retry = (b"retry-secret", b"body-hash")
        assert restarted.reserve("second-check", "third", retry, repair_of=("interrupted", "second"),
                                 owner="editor")[0] == "reserved"
        assert restarted.reserve("duplicate", "unused", retry, repair_of=("interrupted", "second"),
                                 owner="editor") == ("replayed", "second-check")
        restarted.finish("second-check", {"status": "blocked"}, expiry, None)
        restarted.finish("second-check", {"status": "blocked"}, expiry, None)
        assert restarted.lookup("second-check", "third", owner="editor").report["repair"]["failed_attempts"] == 2

        previous = ("second-check", "third")
        assert restarted.reserve("third-check", "fourth", repair_of=previous, owner="editor")[0] == "reserved"
        restarted.finish("third-check", {"status": "blocked"}, expiry, None)
        final = restarted.lookup("third-check", "fourth", owner="editor").report
        assert final["draft_id"] == "original"
        assert final["repair"] == {"failed_attempts": 3, "failure_limit": 3, "available": False}
        assert restarted.reserve("over-limit", "unused", repair_of=("third-check", "fourth"),
                                 owner="editor")[0] == "repair_limit"


def test_failed_worker_start_returns_repair_to_previous_job(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    with store.server_session():
        assert store.reserve("original", "secret")[0] == "reserved"
        store.finish("original", {"status": "blocked"}, time.time() + 90, None)
        assert store.reserve("aborted", "second", repair_of=("original", "secret"))[0] == "reserved"
        store.delete_reservation("aborted")
        assert store.lookup("original", "secret").report["repair"]["available"]
        assert store.reserve("replacement", "third", repair_of=("original", "secret"))[0] == "reserved"
