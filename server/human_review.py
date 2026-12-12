"""Give a local editor the exact artifacts and collect a manual verdict."""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
import time
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from server.delivery_core import MAX_BUNDLE_INPUT, Review, json_bytes, sha256


MAX_VERDICT_BYTES = 32_768
PACKET = "review-packet.zip"
VERDICT = "verdict.json"
CASE_NAME = re.compile(r"[0-9a-f]{12}-[a-z0-9_]+")
REVISION = re.compile(r"[0-9a-f]{64}")


def read_limited(path: Path, maximum: int) -> bytes:
    with path.open("rb") as file:
        data = file.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError(f"{path.name} exceeds the size limit.")
    return data


def prepare(inbox: Path, packet: dict, expires_at: float) -> Path:
    files = {}
    for name, encoded in packet["files"].items():
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or ":" in name or chr(92) in name:
            raise ValueError("Invalid artifact path in reviewer packet.")
        files[name] = base64.b64decode(encoded, validate=True)
    if not files or sum(map(len, files.values())) > MAX_BUNDLE_INPUT:
        raise ValueError("Review packet contains no files or exceeds the limit.")
    hashes = {name: sha256(data) for name, data in files.items()}
    revision = sha256(json_bytes(hashes))
    if revision != packet["revision_sha256"]:
        raise ValueError("Review packet does not match its revision digest.")

    inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
    case = Path(tempfile.mkdtemp(prefix=f"{revision[:12]}-", dir=inbox))
    template = dict.fromkeys(Review.model_fields)
    template.update(revision_sha256=revision, p0=[], notes="")
    metadata = {"revision_sha256": revision, "rubric_version": packet["rubric_version"],
                "files": hashes, "expires_at_epoch": expires_at}
    temporary = case / ".building.zip"
    with ZipFile(temporary, "w", ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(f"artifacts/{name}", data)
        archive.writestr("revision.json", json_bytes(metadata))
        archive.writestr("rubric.md", packet["rubric"])
        archive.writestr("review-schema.json", json_bytes(packet["verdict_schema"]))
        archive.writestr("verdict-template.json", json_bytes(template))
    os.replace(temporary, case / PACKET)
    return case


def wait_for_verdict(inbox: Path, timeout: int) -> Review:
    limit = (MAX_BUNDLE_INPUT * 4 // 3) + 1024 * 1024
    data = sys.stdin.buffer.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Reviewer input exceeds the size limit.")
    packet = json.loads(data)
    deadline = time.monotonic() + timeout
    case = prepare(inbox, packet, time.time() + timeout)
    target = case / VERDICT
    while True:
        try:
            decision = Review.model_validate_json(read_limited(target, MAX_VERDICT_BYTES))
        except FileNotFoundError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError("The human review deadline elapsed.")
            time.sleep(min(0.25, remaining))
            continue
        if decision.revision_sha256 != packet["revision_sha256"]:
            raise ValueError("Verdict belongs to another revision.")
        return decision


def read_revision(case: Path) -> dict:
    with ZipFile(case / PACKET) as archive:
        with archive.open("revision.json") as file:
            data = file.read(32_769)
    if len(data) > 32_768:
        raise ValueError("Review packet revision metadata exceeds the size limit.")
    metadata = json.loads(data)
    if not isinstance(metadata, dict):
        raise ValueError("Invalid review packet revision metadata.")
    return metadata


def submit(case: Path, source: Path) -> None:
    decision = Review.model_validate_json(read_limited(source, MAX_VERDICT_BYTES))
    metadata = read_revision(case)
    if time.time() >= metadata["expires_at_epoch"]:
        raise ValueError("The human review deadline elapsed.")
    if decision.revision_sha256 != metadata["revision_sha256"]:
        raise ValueError("Verdict belongs to another revision.")
    # Publish a complete verdict in one step and never overwrite a prior decision.
    with tempfile.NamedTemporaryFile(dir=case, prefix=".verdict-", delete=False) as temporary:
        scratch = Path(temporary.name)
        temporary.write(json_bytes(decision.model_dump()))
    try:
        os.link(scratch, case / VERDICT)
    finally:
        scratch.unlink(missing_ok=True)


def is_plain_path(path: Path, expected_type) -> bool:
    info = path.lstat()
    return expected_type(info.st_mode) and not (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def prune_inbox(inbox: Path, retain_hours: int, *, apply: bool) -> int:
    if retain_hours < 0:
        raise ValueError("Retention hours must be zero or greater.")
    if not is_plain_path(inbox, stat.S_ISDIR):
        raise ValueError("The review inbox must be a directory without a symlink or junction.")
    cutoff = time.time() - retain_hours * 3600
    failed = False
    for case in sorted(inbox.iterdir()):
        if not CASE_NAME.fullmatch(case.name):
            continue
        try:
            if not is_plain_path(case, stat.S_ISDIR):
                continue
            entries = set(case.iterdir())
            packet, verdict = case / PACKET, case / VERDICT
            if entries not in ({packet}, {packet, verdict}):
                continue
            if not all(is_plain_path(entry, stat.S_ISREG) for entry in entries):
                continue
            metadata = read_revision(case)
            revision = metadata["revision_sha256"]
            expiry = metadata["expires_at_epoch"]
            if not isinstance(revision, str) or not REVISION.fullmatch(revision) or revision[:12] != case.name[:12]:
                raise ValueError("Invalid review packet revision.")
            if type(expiry) not in (int, float) or not math.isfinite(expiry) or expiry <= 0:
                raise ValueError("Invalid review packet expiry.")
            if expiry > cutoff:
                continue
            if apply:
                if verdict in entries:
                    verdict.unlink(missing_ok=True)
                packet.unlink()
                case.rmdir()
            print(f"{'Removed' if apply else 'Eligible'} {case.name}")
        except FileNotFoundError:
            # Another operator may have removed the case.
            continue
        except (OSError, BadZipFile, ValueError, KeyError, OverflowError):
            print(f"Could not process review case {case.name}.", file=sys.stderr)
            failed = True
    return int(failed)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    wait = commands.add_parser("wait", help="Read the backend packet and wait for an editor's verdict.")
    wait.add_argument("--inbox", type=Path, required=True)
    wait.add_argument("--wait-seconds", type=int, default=600)
    save = commands.add_parser("submit", help="Validate and submit a completed verdict template.")
    save.add_argument("case", type=Path)
    save.add_argument("verdict", type=Path)
    prune = commands.add_parser("prune", help="List or remove expired cases from a private inbox.")
    prune.add_argument("--inbox", type=Path, required=True)
    prune.add_argument("--retain-hours", type=int, required=True, help="Hours to keep a case after its review deadline.")
    prune.add_argument("--apply", action="store_true", help="Remove eligible cases. The default lists them.")
    args = parser.parse_args()

    try:
        if args.action == "wait":
            if not 1 <= args.wait_seconds <= 890:
                raise ValueError("Review wait must be between 1 and 890 seconds.")
            print(wait_for_verdict(args.inbox, args.wait_seconds).model_dump_json())
        elif args.action == "submit":
            submit(args.case, args.verdict)
            print("Verdict accepted.")
        else:
            return prune_inbox(args.inbox, args.retain_hours, apply=args.apply)
    except (OSError, BadZipFile, ValueError, TypeError, KeyError, OverflowError) as exc:
        print(f"Review failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
