"""Deterministic reviewer process for transport and integrity tests only."""

import base64
import hashlib
import json
import sys


packet = json.load(sys.stdin)
artifacts = {name: base64.b64decode(data) for name, data in packet["files"].items()}
assert any(data.startswith(b"%PDF") for data in artifacts.values())
assert sum(name.startswith("preview/") for name in artifacts) == 4
assert "hero-credit.json" in artifacts
hashes = {name: hashlib.sha256(data).hexdigest() for name, data in artifacts.items()}
revision = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
assert revision == packet["revision_sha256"]
mode = sys.argv[1]
print(json.dumps({
    "revision_sha256": "0" * 64 if mode == "stale" else revision,
    "content": 8 if mode == "low" else 29,
    "seo": 23,
    "trust": 14,
    "technical": 14,
    "citation_readiness": 14,
    "p0": ["A blocking finding from the fixture."] if mode == "p0" else [],
    "notes": "Synthetic review for integration tests. This is not an editorial judgment.",
}))
