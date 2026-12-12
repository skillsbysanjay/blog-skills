"""Prove that ending one worker also stops its local child."""

import os
import subprocess
import sys
import time

import pytest

from server.delivery_core import DeliveryError, DeliveryInput, review_bundle
from server.delivery_worker import run_process, run_worker
from server.process_env import native_python
from server.review_process import MAX_REVIEW_OUTPUT


def test_worker_timeout_stops_its_child(tmp_path):
    started = tmp_path / "started"
    escaped = tmp_path / "escaped"
    child = (
        "from pathlib import Path; import sys, time; "
        "Path(sys.argv[1]).touch(); time.sleep(4); Path(sys.argv[2]).touch()"
    )
    parent = (
        "import subprocess, sys; sys.stdin.read(); "
        "subprocess.run([sys.argv[1], '-c', sys.argv[2], *sys.argv[3:]], check=True)"
    )
    executable = native_python()
    script = [executable, "-c", parent, executable, child, str(started), str(escaped)]
    with pytest.raises(subprocess.TimeoutExpired):
        run_process(script, b"go", dict(os.environ), timeout=3)
    assert started.exists(), "The child must have started before the timeout"
    time.sleep(4)
    assert not escaped.exists()


def test_delivery_processes_keep_reviewer_settings_and_drop_backend_credentials(monkeypatch):
    names = ("BLOG_DELIVERY_LOCAL_TOKEN", "BLOG_GOOGLE_GRANT_KEY", "BLOG_GEMINI_MEDIA_KEY",
             "BLOG_ADS_DEVELOPER_TOKEN", "blog_pagespeed_api_key")
    for name in names:
        monkeypatch.setenv(name, "fixture-backend-value")
    monkeypatch.setenv("BLOG_REVIEW_OPENAI_API_KEY", "fixture-review-value")
    probe = (
        "import os; "
        "assert not {name.upper() for name in os.environ}.intersection("
        + repr(tuple(name.upper() for name in names)) + "); "
        "assert os.environ['BLOG_REVIEW_OPENAI_API_KEY'] == 'fixture-review-value'; "
        "assert os.environ.get('PATH'); "
    )

    def probe_worker(command, payload, environment, timeout):
        assert run_process([native_python(), "-c", probe], b"", environment, timeout) == 0
        return 1  # This subprocess only checks the environment.

    monkeypatch.setattr("server.delivery_worker.run_process", probe_worker)
    request = DeliveryInput(slug="probe", markdown="# Probe", hero_base64="placeholder",
                            hero_credit="Fixture", hero_license="CC0-1.0")
    report, archive = run_worker(request, ("not-invoked",), review_timeout=1, timeout=10)
    assert report["status"] == "blocked" and archive is None

    reviewer = probe + (
        "import json, sys; packet = json.load(sys.stdin); "
        "print(json.dumps(dict(revision_sha256=packet['revision_sha256'], content=30, seo=25, "
        "trust=15, technical=15, citation_readiness=15, p0=[], notes='Fixture')))"
    )
    assert review_bundle((sys.executable, "-c", reviewer), "a" * 64, {}, timeout=10).score == 100


def test_configured_worker_launcher_is_used_without_unsandboxed_retry(tmp_path, monkeypatch):
    launcher = tmp_path / "operator-launcher"
    calls = []

    def refuse(command, payload, environment, timeout):
        calls.append(command)
        assert command[0] == str(launcher)
        assert command[1] == environment["TMPDIR"] == command[-1]
        assert command[3:5] == ["-m", "server.delivery_worker"]
        return 1

    monkeypatch.setattr("server.delivery_worker.run_process", refuse)
    draft = DeliveryInput(slug="sandbox", markdown="# Sandbox fixture", hero_base64="placeholder",
                          hero_credit="Fixture", hero_license="CC0-1.0")
    report, archive = run_worker(draft, ("unused",), review_timeout=1, launcher=launcher)
    assert report["status"] == "blocked" and archive is None
    assert len(calls) == 1


def test_reviewer_stops_reading_after_the_verdict_limit():
    review = (
        "import sys,time; "
        f"sys.stdout.buffer.write(b'x' * {MAX_REVIEW_OUTPUT + 1}); sys.stdout.buffer.flush(); "
        "time.sleep(10);"
    )
    with pytest.raises(DeliveryError, match="exceeds 32 KiB"):
        review_bundle((sys.executable, "-c", review), "a" * 64, {}, timeout=4)


def test_reviewer_accepts_a_verdict_at_the_limit_with_diagnostic_output():
    review = (
        "import json, sys; packet = json.load(sys.stdin); "
        "verdict = json.dumps(dict(revision_sha256=packet['revision_sha256'], content=30, seo=25, "
        "trust=15, technical=15, citation_readiness=15, p0=[], notes='Fixture')).encode(); "
        "sys.stderr.buffer.write(b'x' * 65536); "
        f"sys.stdout.buffer.write(verdict.ljust({MAX_REVIEW_OUTPUT}));"
    )
    assert review_bundle((sys.executable, "-c", review), "a" * 64, {}, timeout=10).score == 100


def test_reviewer_timeout_covers_process_exit_after_stdout_closes():
    review = "import os,time; os.close(1); time.sleep(10);"
    with pytest.raises(subprocess.TimeoutExpired):
        review_bundle((sys.executable, "-c", review), "a" * 64, {}, timeout=2)
