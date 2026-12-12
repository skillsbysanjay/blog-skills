"""Read a reviewer's verdict within a byte limit and a shared deadline."""

from __future__ import annotations

import os
from math import ceil
import select
import subprocess
import tempfile
from time import monotonic, sleep
from typing import Callable


MAX_REVIEW_OUTPUT = 32_768
REVIEW_CALL_LIMIT_EXIT = 75
REVIEW_CALL_LIMIT_MARKER = b'{"status":"review_daily_call_limit"}\n'


class ReviewOutputLimit(ValueError):
    pass


def _windows_pipe_reader(descriptor: int) -> Callable[[], int | None]:
    import ctypes
    from ctypes import wintypes
    import msvcrt

    peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    dword_pointer = ctypes.POINTER(wintypes.DWORD)
    peek.argtypes = (wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, dword_pointer, dword_pointer, dword_pointer)
    peek.restype = wintypes.BOOL
    handle = msvcrt.get_osfhandle(descriptor)
    closed_pipe_errors = {109, 232, 233}  # Broken pipe, no data, or pipe disconnected.

    def available() -> int | None:
        count = wintypes.DWORD()
        if peek(handle, None, 0, None, ctypes.byref(count), None):
            return count.value
        error = ctypes.get_last_error()
        if error in closed_pipe_errors:
            return None
        raise ctypes.WinError(error)

    return available


def _read_verdict(process: subprocess.Popen, deadline: float, timeout: float) -> bytes:
    assert process.stdout is not None
    descriptor = process.stdout.fileno()
    windows_available = None
    if os.name == "nt":
        windows_available = _windows_pipe_reader(descriptor)
    else:
        poller = select.poll()
        poller.register(descriptor, select.POLLIN)
    output = bytearray()
    while True:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(process.args, timeout)
        size = MAX_REVIEW_OUTPUT + 1 - len(output)
        if windows_available is not None:
            available = windows_available()
            if available is None:
                break
            if available == 0:
                sleep(min(remaining, 0.02))
                continue
            size = min(size, available)
        elif not poller.poll(ceil(remaining * 1000)):
            raise subprocess.TimeoutExpired(process.args, timeout)
        chunk = os.read(descriptor, size)
        if not chunk:
            break
        output.extend(chunk)
        if len(output) > MAX_REVIEW_OUTPUT:
            raise ReviewOutputLimit("Reviewer output exceeds 32 KiB.")
    return bytes(output)


def run_reviewer(command: list[str], payload: bytes, environment: dict[str, str], timeout: float) -> tuple[int, bytes]:
    # A separate input file lets the reviewer read large evidence without blocking
    # the parent when it starts writing a verdict or exits before reading.
    with tempfile.TemporaryFile() as source:
        source.write(payload)
        source.seek(0)
        deadline = monotonic() + timeout
        with subprocess.Popen(command, stdin=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env=environment, bufsize=0) as process:
            try:
                output = _read_verdict(process, deadline, timeout)
                return process.wait(timeout=max(0, deadline - monotonic())), output
            finally:
                if process.poll() is None:
                    process.kill()
