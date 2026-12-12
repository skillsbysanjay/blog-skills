"""Prepare the delivery subprocess environment and Windows Python executable."""

from __future__ import annotations

import os
import shutil
import sys
import sysconfig


DELIVERY_PYTHON_ENV = {
    "BLOG_DELIVERY_PYTHON_ENTRY",
    "BLOG_DELIVERY_NATIVE_PYTHON",
    "BLOG_DELIVERY_PYTHON_SITE",
}


def delivery_environment() -> dict[str, str]:
    """Pass reviewer configuration and Python routing without backend credentials."""
    environment = {}
    for name, value in os.environ.items():
        key = name.upper()
        if key.startswith("BLOG_REVIEW_") or key in DELIVERY_PYTHON_ENV or not key.startswith("BLOG_"):
            environment[name] = value
    return environment


def native_python() -> str:
    if os.name == "nt":
        import win32api

        return win32api.GetModuleFileName(0)
    return sys.executable


def prepare_python_command(command: list[str], environment: dict[str, str]) -> list[str]:
    if os.name != "nt":
        return command
    original = environment.setdefault("BLOG_DELIVERY_PYTHON_ENTRY", sys.executable)
    native = environment.get("BLOG_DELIVERY_NATIVE_PYTHON")
    if native is None:
        native = native_python()
        environment["BLOG_DELIVERY_NATIVE_PYTHON"] = native
    resolved = shutil.which(command[0], path=environment.get("PATH")) or command[0]
    known = {os.path.normcase(os.path.abspath(path)) for path in (original, sys.executable, native)}
    if os.path.normcase(os.path.abspath(resolved)) not in known:
        return command
    packages = environment.setdefault("BLOG_DELIVERY_PYTHON_SITE", sysconfig.get_path("purelib"))
    entries = environment.get("PYTHONPATH", "").split(os.pathsep)
    environment["PYTHONPATH"] = os.pathsep.join([packages, *(path for path in entries if path and path != packages)])
    return [native, *command[1:]]
