"""Provision and resolve per-principal Google OAuth grants for the hosted server."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from functools import partial
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Annotated, Literal

from cryptography.fernet import Fernet, InvalidToken
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError
from requests import Session

from server.google_reports import GA4_SCOPE, SEARCH_SCOPE, GoogleReportError
from server.oauth import _https_url, owner_for_subject


Provider = Literal["search-console", "ga4", "google-ads", "gemini-notebook", "gemini-notebook-personal"]
SCOPES: dict[Provider, str] = {
    "search-console": SEARCH_SCOPE, "ga4": GA4_SCOPE, "google-ads": "https://www.googleapis.com/auth/adwords",
    "gemini-notebook": "https://www.googleapis.com/auth/discoveryengine.readwrite",
    "gemini-notebook-personal": "https://www.googleapis.com/auth/notebook.readonly",
}
TOKEN_URI = "https://oauth2.googleapis.com/token"
MAX_GRANT_BYTES = 32_768


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    owner: Annotated[str, Field(pattern=r"^oidc:[a-f0-9]{64}$")]
    provider: Provider
    client_id: Annotated[str, Field(min_length=1, max_length=1_024)]
    client_secret: SecretStr
    refresh_token: SecretStr

    def credentials(self) -> Credentials:
        return Credentials(
            token=None, client_id=self.client_id, client_secret=self.client_secret.get_secret_value(),
            refresh_token=self.refresh_token.get_secret_value(), token_uri=TOKEN_URI, scopes=[SCOPES[self.provider]],
        )


def grant_path(root: Path, owner: str, provider: Provider) -> Path:
    if not re.fullmatch(r"oidc:[a-f0-9]{64}", owner) or provider not in SCOPES:
        raise GoogleReportError("google_not_connected", "No Google consent grant is configured for this user.")
    return root / f"{owner.removeprefix('oidc:')}.{provider}.grant"


@dataclass
class CachedGrant:
    encrypted: bytes
    credentials: Credentials
    lock: Lock


class GoogleGrants:
    def __init__(self, directory: Path, key: str):
        self.root = directory.resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("Google grants must be stored in a directory.")
        self.encryption = Fernet(key)
        self._cache: dict[Path, CachedGrant] = {}
        self._lock = Lock()

    def _load(self, owner: str, provider: Provider) -> CachedGrant:
        path = grant_path(self.root, owner, provider)
        with self._lock:
            try:
                with path.open("rb") as source:
                    encrypted = source.read(MAX_GRANT_BYTES + 1)
            except FileNotFoundError:
                self._cache.pop(path, None)
                raise GoogleReportError("google_not_connected", "No Google consent grant is configured for this user.") from None
            except OSError:
                raise GoogleReportError("google_grant_unavailable", "The operator could not read the Google grant.") from None
            cached = self._cache.get(path)
            if cached is not None and encrypted == cached.encrypted:
                return cached
            self._cache.pop(path, None)
            try:
                if len(encrypted) > MAX_GRANT_BYTES:
                    raise ValueError("Grant is too large.")
                grant = Grant.model_validate_json(self.encryption.decrypt(encrypted))
                if (grant.owner, grant.provider) != (owner, provider):
                    raise ValueError("Grant binding disagrees with its file name.")
            except (InvalidToken, ValidationError, ValueError):
                raise GoogleReportError("google_grant_unavailable", "The Google grant is invalid. Ask the operator to reconnect it.") from None
            found = CachedGrant(encrypted, grant.credentials(), Lock())
            self._cache[path] = found
            return found

    def token(self, owner: str, provider: Provider) -> str:
        grant = self._load(owner, provider)
        with grant.lock:
            credentials = grant.credentials
            if not credentials.valid:
                try:
                    with Session() as session:
                        session.trust_env = False
                        credentials.refresh(partial(Request(session=session), timeout=12))
                except RefreshError as exc:
                    if exc.retryable:
                        raise GoogleReportError("google_unavailable", "Google authorization could not be refreshed right now.") from None
                    raise GoogleReportError("google_reauthorization_required", "Google consent needs to be renewed.") from None
                except TransportError:
                    raise GoogleReportError("google_unavailable", "Google authorization could not be reached.") from None
            if not credentials.token or (credentials.granted_scopes is not None
                                         and set(credentials.granted_scopes) != {SCOPES[provider]}):
                self.invalidate(owner, provider)
                raise GoogleReportError("google_reauthorization_required", "Reconnect the provider with its configured permission.")
            return credentials.token

    def invalidate(self, owner: str, provider: Provider) -> None:
        with self._lock:
            self._cache.pop(grant_path(self.root, owner, provider), None)


def write_grant(path: Path, grant: Grant, encryption: Fernet) -> None:
    data = grant.model_dump(exclude={"client_secret", "refresh_token"})
    data["client_secret"] = grant.client_secret.get_secret_value()
    data["refresh_token"] = grant.refresh_token.get_secret_value()
    encoded = encryption.encrypt(json.dumps(data).encode())
    with NamedTemporaryFile(dir=path.parent, delete=False) as staging:
        temporary = Path(staging.name)
        try:
            staging.write(encoded)
            staging.flush()
            os.fsync(staging.fileno())
        except BaseException:
            staging.close()
            temporary.unlink()
            raise
    try:
        os.link(temporary, path)
    finally:
        temporary.unlink()


def main() -> None:
    from google_auth_oauthlib.flow import InstalledAppFlow
    from oauthlib.oauth2 import OAuth2Error

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issuer", required=True, help="Exact issuer from the hosted MCP OAuth configuration.")
    parser.add_argument("--subject", required=True, help="Verified MCP OAuth subject of the consenting user.")
    parser.add_argument("--provider", required=True, choices=tuple(SCOPES))
    parser.add_argument("--desktop-client", type=Path, required=True, help="A Google OAuth desktop client JSON export.")
    parser.add_argument("--grants-dir", type=Path, required=True, help="Existing private directory for encrypted grants.")
    args = parser.parse_args()
    try:
        issuer = _https_url(args.issuer)
        if not 1 <= len(args.subject) <= 512:
            raise ValueError("Supply a valid MCP subject.")
        grants = GoogleGrants(args.grants_dir, os.environ.get("BLOG_GOOGLE_GRANT_KEY", ""))
        owner = owner_for_subject(issuer, args.subject)
        destination = grant_path(grants.root, owner, args.provider)
        if destination.exists():
            parser.error("A grant already exists. Revoke and remove it before enrolling a replacement.")
        desktop = json.loads(args.desktop_client.read_text(encoding="utf-8")).get("installed")
        if not isinstance(desktop, dict):
            parser.error("Use a Google OAuth desktop client configuration.")
        client = {key: desktop[key] for key in ("client_id", "client_secret")}
        client.update(auth_uri="https://accounts.google.com/o/oauth2/v2/auth", token_uri=TOKEN_URI)
        flow = InstalledAppFlow.from_client_config(
            {"installed": client}, scopes=[SCOPES[args.provider]], autogenerate_code_verifier=True,
        )
        authorized = flow.run_local_server(host="127.0.0.1", port=0, timeout_seconds=180,
                                           authorization_prompt_message=None, prompt="consent")
        if not authorized.refresh_token or (authorized.granted_scopes is not None
                                            and set(authorized.granted_scopes) != {SCOPES[args.provider]}):
            parser.error("Google did not grant the requested offline permission for this provider.")
        grant = Grant(owner=owner, provider=args.provider, client_id=authorized.client_id,
                      client_secret=authorized.client_secret, refresh_token=authorized.refresh_token)
        write_grant(destination, grant, grants.encryption)
    except (ValueError, KeyError, AttributeError, OSError, OAuth2Error, TransportError):
        parser.error("Google enrollment failed. Check the client configuration, key, private directory and consent.")
    print("Encrypted Google grant enrolled.")


if __name__ == "__main__":
    main()
