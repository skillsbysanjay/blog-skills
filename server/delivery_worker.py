"""Run one delivery in a bounded process tree, separate from the MCP or SQLite service."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from uuid import uuid4

from server.delivery_core import DeliveryInput, MAX_BUNDLE_INPUT, ReviewBaseline, deliver, json_bytes
from server.process_env import delivery_environment, prepare_python_command

MAX_REQUEST = 10 * 1024 * 1024
MAX_REPORT = 2 * 1024 * 1024


def read_limited(path: Path, limit: int) -> bytes:
    with path.open("rb") as source:
        value = source.read(limit + 1)
    if len(value) > limit:
        raise ValueError("Delivery worker output exceeds its limit.")
    return value


def run_windows(command: list[str], payload: bytes, environment: dict[str, str], timeout: float) -> int:
    import msvcrt
    import win32api
    import win32con
    import win32event
    import win32job
    import win32process

    current = win32api.GetCurrentProcess()

    def inherit(file) -> object:
        return win32api.DuplicateHandle(
            current, msvcrt.get_osfhandle(file.fileno()), current,
            0, True, win32con.DUPLICATE_SAME_ACCESS,
        )

    with tempfile.TemporaryFile() as source, open(os.devnull, "wb") as null:
        source.write(payload)
        source.seek(0)
        stdin, output = inherit(source), inherit(null)
        job = win32job.CreateJobObject(None, f"BlogDelivery-{uuid4().hex}")
        process = thread = None
        try:
            limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
            limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
            startup = win32process.STARTUPINFO()
            startup.dwFlags = subprocess.STARTF_USESTDHANDLES
            startup.hStdInput = stdin
            startup.hStdOutput = startup.hStdError = output
            # Attach the initial process before it can launch the Store Python
            # redirector, Chromium, or any other child.
            process, thread, _, _ = win32process.CreateProcess(
                command[0], subprocess.list2cmdline(command), None, None, True,
                win32con.CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW,
                environment, None, startup,
            )
            try:
                win32job.AssignProcessToJobObject(job, process)
            except Exception:
                win32api.TerminateProcess(process, 1)
                raise
            win32process.ResumeThread(thread)
            if win32event.WaitForSingleObject(process, math.ceil(timeout * 1000)) == win32event.WAIT_TIMEOUT:
                raise subprocess.TimeoutExpired(command, timeout)
            return win32process.GetExitCodeProcess(process)
        finally:
            win32job.TerminateJobObject(job, 1)
            job.Close()
            if process is not None:
                win32event.WaitForSingleObject(process, 5_000)
                process.Close()
            if thread is not None:
                thread.Close()
            stdin.Close()
            output.Close()


def run_process(command: list[str], payload: bytes, environment: dict[str, str], timeout: float) -> int:
    if os.name == "nt":
        return run_windows(command, payload, environment, timeout)
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, env=environment, start_new_session=True) as worker:
        try:
            worker.communicate(payload, timeout=timeout)
            return worker.returncode
        finally:
            try:
                os.killpg(worker.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

def run_worker(
    draft: DeliveryInput, reviewer: tuple[str, ...], *, review_timeout: int, timeout: int | None = None,
    launcher: Path | None = None, baseline: ReviewBaseline | None = None,
) -> tuple[dict, bytes | None]:
    deadline = timeout if timeout is not None else review_timeout + 180
    try:
        with tempfile.TemporaryDirectory(prefix="blog-worker-") as folder:
            directory = Path(folder)
            environment = delivery_environment()
            environment.update(TMP=str(directory), TEMP=str(directory), TMPDIR=str(directory))
            request = json_bytes({
                "draft": draft.model_dump(), "reviewer": reviewer, "review_timeout": review_timeout,
                "baseline": baseline.model_dump() if baseline is not None else None,
            })
            command = prepare_python_command([sys.executable, "-m", "server.delivery_worker", str(directory)],
                                              environment)
            if launcher is not None:
                command = [str(launcher), str(directory), *command]
            if run_process(command, request, environment, deadline) != 0:
                raise ValueError("The delivery worker failed.")
            report = json.loads(read_limited(directory / "result.json", MAX_REPORT))
            if report["status"] == "verified":
                archive = read_limited(directory / "result.zip", MAX_BUNDLE_INPUT + MAX_REPORT)
                return report, archive
            if report["status"] not in {"blocked", "interrupted"}:
                raise ValueError("The delivery worker returned an unknown status.")
            return report, None
    except subprocess.TimeoutExpired:
        message = "Delivery exceeded its time limit. The worker and its child processes were stopped."
    except (OSError, ValueError, KeyError, RuntimeError):
        message = "The delivery worker could not produce a report."
    return {"schema_version": 1, "status": "blocked", "gates": [], "message": message}, None


def main() -> int:
    directory = Path(sys.argv[1])
    data = sys.stdin.buffer.read(MAX_REQUEST + 1)
    if len(data) > MAX_REQUEST:
        return 1
    request = json.loads(data)
    baseline = request.get("baseline")
    report, archive = deliver(DeliveryInput.model_validate(request["draft"]), tuple(request["reviewer"]),
                              review_timeout=request["review_timeout"],
                              baseline=ReviewBaseline.model_validate(baseline) if baseline is not None else None)
    if archive is not None:
        (directory / "result.zip").write_bytes(archive)
    (directory / "result.json").write_bytes(json_bytes(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
