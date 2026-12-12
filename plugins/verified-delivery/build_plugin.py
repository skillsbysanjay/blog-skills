"""Build the combined editorial and verified-delivery plugin for a configured MCP endpoint."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

PACKAGE = Path(__file__).resolve().parent
REPO = PACKAGE.parents[1]
EDITORIAL = PACKAGE.parent / "editorial-pilot"
sys.path.insert(0, str(PACKAGE.parent))
from skill_assets import skill_entries


def https_endpoint(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"https://[A-Za-z0-9:/._~%+-]+", value):
        raise ValueError("Endpoints must be absolute HTTPS URLs without credentials, queries or fragments.")
    parsed = urlsplit(value)
    if not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("An endpoint is missing a hostname.")
    _ = parsed.port
    return value


def build_mcp(config: dict) -> dict:
    if not isinstance(config, dict):
        raise ValueError("The connection configuration must be a JSON object.")
    required = {"resource", "authorizationUrl", "tokenUrl", "client"}
    if not required <= set(config) <= required | {"registrationUrl"}:
        raise ValueError("Use only resource, authorizationUrl, tokenUrl, client and optional registrationUrl.")
    resource = https_endpoint(config["resource"])
    if urlsplit(resource).path != "/mcp":
        raise ValueError("The resource URL must end in /mcp.")
    client = config["client"]
    if not isinstance(client, dict) or client.get("mode") not in {"provided", "dcr", "cimd"}:
        raise ValueError("Specify provided, dcr or cimd for the OAuth client mode.")
    mode = client["mode"]
    auth = {
        "type": "oauth",
        "resource": resource,
        "authorizationUrl": https_endpoint(config["authorizationUrl"]),
        "tokenUrl": https_endpoint(config["tokenUrl"]),
        "client": {"mode": mode},
    }
    if mode == "provided":
        if not {"mode", "clientId"} <= set(client) <= {"mode", "clientId", "tokenEndpointAuthMethod"}:
            raise ValueError("A provided client accepts only its public client ID and authentication method.")
        identifier = client["clientId"]
        if not isinstance(identifier, str) or not identifier.strip():
            raise ValueError("A provided client needs a nonempty client ID.")
        auth["client"]["clientId"] = identifier
        method = client.get("tokenEndpointAuthMethod")
        if method is not None:
            if method not in ("none", "client_secret_post", "client_secret_basic", "private_key_jwt"):
                raise ValueError("Unknown OAuth token endpoint authentication method.")
            auth["client"]["tokenEndpointAuthMethod"] = method
    elif set(client) != {"mode"}:
        raise ValueError("CIMD and DCR client objects contain only the mode.")
    if mode == "dcr":
        if "registrationUrl" not in config:
            raise ValueError("DCR requires registrationUrl.")
        auth["registrationUrl"] = https_endpoint(config["registrationUrl"])
    elif "registrationUrl" in config:
        raise ValueError("registrationUrl is only supported with DCR.")
    return {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
        "mcpServers": {
            "blog-delivery": {
                "type": "streamable-http",
                "url": resource,
                "extensions": {"com.openai": {"auth": auth}},
            },
        },
    }


def pack(connection: dict, destination: Path) -> None:
    mcp = build_mcp(connection)
    files = {name: (REPO / name).read_bytes() for name in ("LICENSE", "NOTICE")}
    files["plugin.json"] = (PACKAGE / "plugin.json").read_bytes()
    files["mcp.json"] = (json.dumps(mcp, sort_keys=True, indent=2) + "\n").encode("utf-8")
    for root in (EDITORIAL, PACKAGE):
        for skill in sorted((root / "skills").glob("*/SKILL.md")):
            for relative, content in skill_entries(skill.parent).items():
                name = f"skills/{skill.parent.name}/{relative}"
                if name in files:
                    raise ValueError(f"Duplicate skill file: {name}")
                files[name] = content
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, "w") as bundle:
        for name, data in sorted(files.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            bundle.writestr(entry, data, compress_type=ZIP_DEFLATED)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("connection", type=Path, help="Private JSON configuration with OAuth endpoint URLs and client mode.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        pack(json.loads(args.connection.read_text(encoding="utf-8")), args.output)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    print(args.output.resolve())


if __name__ == "__main__":
    main()
