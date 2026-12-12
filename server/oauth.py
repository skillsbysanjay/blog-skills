"""Validate RFC 9068 JWT access tokens for the hosted MCP transport."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
from urllib.parse import urlsplit

import jwt

READ_SCOPE = "blog:read"
WRITE_SCOPE = "blog:write"


def owner_for_subject(issuer: str, subject: str) -> str:
    owner = hashlib.sha256(json.dumps([issuer, subject], ensure_ascii=True).encode("ascii")).hexdigest()
    return f"oidc:{owner}"


def _https_url(value: str) -> str:
    if not isinstance(value, str) or not value.isascii() or not re.fullmatch(r"https://[^\s]+", value):
        raise ValueError("OAuth endpoints must use HTTPS.")
    parts = urlsplit(value)
    if not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("OAuth endpoint configuration is invalid.")
    _ = parts.port  # Reject a malformed port at startup.
    return value


@dataclass(frozen=True)
class Identity:
    owner: str
    scopes: frozenset[str]


@dataclass(frozen=True)
class OAuthConfig:
    issuer: str
    resource: str
    jwks_url: str

    def __post_init__(self):
        for url in (self.issuer, self.resource, self.jwks_url):
            _https_url(url)
        if urlsplit(self.resource).path != "/mcp" or not self.resource.endswith("/mcp"):
            raise ValueError("Configure the full public MCP resource URL ending in /mcp.")

    @property
    def origin(self) -> str:
        return f"https://{urlsplit(self.resource).netloc}"

    @property
    def metadata_path(self) -> str:
        return "/.well-known/oauth-protected-resource/mcp"

    def metadata(self) -> dict:
        return {
            "resource": self.resource,
            "authorization_servers": [self.issuer],
            "scopes_supported": [READ_SCOPE, WRITE_SCOPE],
            "bearer_methods_supported": ["header"],
        }

    def challenge(self, scope: str, error: str) -> str:
        description = ("A valid access token is required." if error == "invalid_token"
                       else "The access token lacks the scope for this action.")
        return (f'Bearer resource_metadata="{self.origin}{self.metadata_path}", '
                f'scope="{scope}", error="{error}", error_description="{description}"')


class JWTVerifier:
    def __init__(self, config: OAuthConfig):
        self.config = config
        # Use only the configured JWKS URL, never URLs embedded in JWT headers.
        self.keys = jwt.PyJWKClient(config.jwks_url, lifespan=300, timeout=5, cooldown_duration=30)

    def verify(self, token: str) -> Identity | None:
        if not token or len(token) > 16_384:
            return None
        try:
            header = jwt.get_unverified_header(token)
            if (
                header.get("typ") not in ("at+jwt", "application/at+jwt")
                or header.get("alg") != "RS256"
                or not isinstance(header.get("kid"), str)
                or not 1 <= len(header["kid"]) <= 256
                or "crit" in header
            ):
                return None
            claims = jwt.decode(
                token,
                self.keys.get_signing_key_from_jwt(token).key,
                algorithms=["RS256"],
                audience=self.config.resource,
                issuer=self.config.issuer,
                options={"require": ["exp", "iat", "aud", "iss", "sub"]},
            )
        except (jwt.PyJWTError, ValueError, TypeError):
            return None
        subject = claims["sub"]
        scope = claims.get("scope", "")
        if not isinstance(subject, str) or not 1 <= len(subject) <= 512 or not isinstance(scope, str):
            return None
        return Identity(owner_for_subject(self.config.issuer, subject), frozenset(scope.split()))
