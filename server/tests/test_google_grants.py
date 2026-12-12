from datetime import datetime, timedelta, timezone
import json
import sys
from types import SimpleNamespace

from cryptography.fernet import Fernet
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
import pytest

from server.google_grants import Grant, GoogleGrants, SCOPES, TOKEN_URI, grant_path, main, write_grant
from server.google_reports import GoogleReportError
from server.oauth import owner_for_subject


ISSUER = "https://auth.example.org"
OWNER = owner_for_subject(ISSUER, "owner")
OTHER = owner_for_subject(ISSUER, "other")


def enroll(store, owner=OWNER, provider="search-console"):
    grant = Grant(owner=owner, provider=provider, client_id="test-client", client_secret="sealed-client-secret",
                  refresh_token="sealed-refresh-token")
    path = grant_path(store.root, owner, provider)
    write_grant(path, grant, store.encryption)
    return path


def test_grants_are_encrypted_scoped_and_never_follow_another_users_binding(tmp_path, monkeypatch):
    grants = GoogleGrants(tmp_path, Fernet.generate_key())
    path = enroll(grants)
    assert b"sealed-refresh-token" not in path.read_bytes()
    with pytest.raises(FileExistsError):
        enroll(grants)
    attempts = []

    def refresh(credentials, _request):
        assert credentials.token_uri == TOKEN_URI
        assert credentials.scopes == [SCOPES["search-console"]]
        attempts.append(1)
        credentials.token = "mock-google-token"
        credentials.expiry = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(tzinfo=None)

    monkeypatch.setattr(Credentials, "refresh", refresh)
    assert grants.token(OWNER, "search-console") == "mock-google-token"
    assert grants.token(OWNER, "search-console") == "mock-google-token"
    assert len(attempts) == 1
    with pytest.raises(GoogleReportError) as absent:
        grants.token(OTHER, "search-console")
    assert absent.value.status == "google_not_connected"
    grant_path(tmp_path, OTHER, "search-console").write_bytes(path.read_bytes())
    with pytest.raises(GoogleReportError) as wrong_owner:
        grants.token(OTHER, "search-console")
    assert wrong_owner.value.status == "google_grant_unavailable"
    path.unlink()
    with pytest.raises(GoogleReportError) as revoked_locally:
        grants.token(OWNER, "search-console")
    assert revoked_locally.value.status == "google_not_connected"


def test_grant_refresh_sanitizes_revocation_and_refuses_broader_scopes(tmp_path, monkeypatch):
    grants = GoogleGrants(tmp_path, Fernet.generate_key())
    enroll(grants, provider="ga4")

    def revoked(*_args):
        raise RefreshError("provider response with sensitive data")

    monkeypatch.setattr(Credentials, "refresh", revoked)
    with pytest.raises(GoogleReportError) as error:
        grants.token(OWNER, "ga4")
    assert error.value.status == "google_reauthorization_required"
    assert "sensitive data" not in str(error.value)

    def expanded(credentials, _request):
        credentials.token = "fixture"
        credentials._granted_scopes = [SCOPES["ga4"], "unexpected-scope"]

    monkeypatch.setattr(Credentials, "refresh", expanded)
    with pytest.raises(GoogleReportError) as expanded_grant:
        grants.token(OWNER, "ga4")
    assert expanded_grant.value.status == "google_reauthorization_required"


def test_enrollment_cli_passes_exact_scope_and_loopback_to_google_library(tmp_path, monkeypatch, capsys):
    key = Fernet.generate_key()
    key_folder = tmp_path / "grants"
    key_folder.mkdir()
    config = tmp_path / "desktop.json"
    config.write_text(json.dumps({"installed": {
        "client_id": "fixture-client", "client_secret": "fixture-secret", "token_uri": "https://wrong.example.org",
    }}), encoding="utf-8")

    def authorize(**kwargs):
        assert kwargs["host"] == "127.0.0.1" and kwargs["port"] == 0
        assert kwargs["prompt"] == "consent" and kwargs["timeout_seconds"] == 180
        return SimpleNamespace(refresh_token="fixture-refresh", granted_scopes=[SCOPES["search-console"]],
                               client_id="fixture-client", client_secret="fixture-secret")

    def build(config, *, scopes, autogenerate_code_verifier):
        assert scopes == [SCOPES["search-console"]]
        assert autogenerate_code_verifier and config["installed"]["token_uri"] == TOKEN_URI
        return SimpleNamespace(run_local_server=authorize)

    monkeypatch.setattr("google_auth_oauthlib.flow.InstalledAppFlow.from_client_config", build)
    monkeypatch.setenv("BLOG_GOOGLE_GRANT_KEY", key.decode("ascii"))
    monkeypatch.setattr(sys, "argv", ["google_grants", "--issuer", ISSUER, "--subject", "owner",
                                     "--provider", "search-console", "--desktop-client", str(config),
                                     "--grants-dir", str(key_folder)])
    main()
    assert "fixture-refresh" not in capsys.readouterr().out
    created = grant_path(key_folder, OWNER, "search-console")
    assert Grant.model_validate_json(Fernet(key).decrypt(created.read_bytes())).owner == OWNER
