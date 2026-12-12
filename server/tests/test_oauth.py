"""Verify the hosted OAuth contract with a locally generated issuer key."""

from __future__ import annotations

import time
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.fernet import Fernet
import jwt
import pytest
from starlette.testclient import TestClient

from server.google_grants import Grant, GoogleGrants, grant_path, write_grant
from server.delivery_core import RUBRIC_VERSION, sha256
from server.job_store import JobStore
from server.mcp_delivery import create_app
from server.oauth import JWTVerifier, OAuthConfig
from server.site_audit import MAX_SNAPSHOT_BYTES


CONFIG = OAuthConfig("https://id.example.org", "https://blog.example.org/mcp", "https://id.example.org/jwks")
OPERATOR_TOKEN = "operator-for-local-tests-0123456789"


@pytest.fixture
def issue_token(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(jwt.PyJWKClient, "get_signing_key_from_jwt",
                        lambda _self, _token: SimpleNamespace(key=key.public_key()))

    def mint(scope="blog:read", *, claims=None, headers=None):
        now = int(time.time())
        return jwt.encode(
            {"iss": CONFIG.issuer, "aud": CONFIG.resource, "sub": "editor-a", "iat": now - 2,
             "exp": now + 90, "scope": scope, **(claims or {})},
            key, algorithm="RS256", headers={"kid": "fixture-key", "typ": "at+jwt", **(headers or {})},
        )

    return mint


@pytest.mark.parametrize(("claims", "headers"), [
    ({"iss": "https://other.example.org"}, {}),
    ({"aud": "https://blog.example.org/other-resource"}, {}),
    ({"exp": 1}, {}),
    ({"iat": 4_000_000_000}, {}),
    ({"sub": ""}, {}),
    ({}, {"typ": "JWT"}),
])
def test_rejects_tokens_outside_access_contract(issue_token, claims, headers):
    verifier = JWTVerifier(CONFIG)
    assert verifier.verify(issue_token()) is not None
    assert verifier.verify(issue_token(claims=claims, headers=headers)) is None


def test_hosted_mcp_challenges_checks_scopes_and_preserves_ownership(tmp_path, issue_token):
    database = tmp_path / "jobs.sqlite3"
    app = create_app(("not-invoked",), OPERATOR_TOKEN, 8765, database, oauth_config=CONFIG,
                     attachment_hosts=["review-files.example.org"])
    with TestClient(app, base_url=CONFIG.origin) as client:
        def rpc(method, params=None, token=None):
            headers = {"Accept": "application/json, text/event-stream"}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            response = client.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
            })
            assert response.status_code == 200, response.text
            return response.json()["result"]

        metadata = client.get(CONFIG.metadata_path)
        assert metadata.json()["resource"] == CONFIG.resource
        assert metadata.json()["authorization_servers"] == [CONFIG.issuer]
        assert client.get("/metrics").status_code == 401
        assert client.get("/metrics", headers={"Authorization": f"Bearer {OPERATOR_TOKEN}"}).status_code == 200

        rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                           "clientInfo": {"name": "fixture", "version": "1"}})
        policies = {tool["name"]: tool["_meta"]["securitySchemes"][0]["scopes"] for tool in rpc("tools/list")["tools"]}
        assert policies["get_delivery"] == ["blog:read"] and policies["delete_delivery"] == ["blog:write"]
        assert policies["schedule_editorial_calendar"] == ["blog:read"]
        assert policies["reconcile_topic_cluster"] == ["blog:read"]
        assert policies["inspect_translation_coverage"] == ["blog:read"]
        assert policies["inspect_translation_sitemaps"] == ["blog:read"]
        manifest = Path(__file__).resolve().parents[2] / "plugins/verified-delivery/plugin.json"
        cases = json.loads(manifest.read_text(encoding="utf-8"))["extensions"]["com.openai"]["review"]["test_cases"]
        expected_tools = {name.strip() for case in cases["positive"] for name in case["tools_triggered"].split(",")}
        assert expected_tools <= policies.keys()
        assert policies["start_delivery_with_files"] == ["blog:write"]
        assert "inspect_approved_blog_pages" not in policies
        args = {"job_id": "a" * 32, "job_token": "job-secret"}
        read_call = {"name": "get_delivery", "arguments": args}
        unauthenticated = rpc("tools/call", read_call, token=OPERATOR_TOKEN)
        assert unauthenticated["isError"]
        assert 'error="invalid_token"' in unauthenticated["_meta"]["mcp/www_authenticate"][0]
        assert CONFIG.metadata_path in unauthenticated["_meta"]["mcp/www_authenticate"][0]
        read_token = issue_token()
        cluster = {
            "seed_keyword": "compost", "pillar": {"id": "P", "title": "Compost", "primary_keyword": "compost"},
            "clusters": [{"name": "Setup", "intent": "select", "posts": [
                {"id": "A", "title": "Choose a bin", "primary_keyword": "compost bin"},
            ]}],
        }
        recorded = rpc("tools/call", {"name": "record_cluster_draft", "arguments": {
            "plan": cluster, "post_id": "P", "markdown": "# Compost",
        }}, token=read_token)["structuredContent"]
        revised = {**cluster, "clusters": [{**cluster["clusters"][0], "intent": "install"}]}
        resumed = rpc("tools/call", {"name": "reconcile_topic_cluster", "arguments": {
            "plan": cluster, "revised_plan": revised, "checkpoint": recorded["checkpoint"],
        }}, token=read_token)["structuredContent"]
        assert resumed["drafted"] == 1 and resumed["next_post"]["group_intent"] == "install"
        coverage_call = {"name": "inspect_translation_coverage", "arguments": {"inventory": {
            "expected_locales": ["en", "fr"], "complete_inventory": True,
            "groups": [{"group_id": "guide", "source_locale": "en", "versions": {"en": None}}],
        }}}
        coverage = rpc("tools/call", coverage_call, token=read_token)["structuredContent"]
        assert coverage["summary"] == {"expected_translations": 1, "url_supplied": 0, "url_pending": 0, "missing": 1}
        assert rpc("tools/call", coverage_call, token=issue_token("blog:write"))["isError"]
        calendar = rpc("tools/call", {"name": "schedule_editorial_calendar", "arguments": {"request": {
            "start": "2027-01-01", "end": "2027-01-10", "weekdays": [1],
            "candidates": [{"id": "post", "title": "An editorial task", "kind": "new"}],
        }}}, token=read_token)
        assert calendar["structuredContent"]["schedule"][0]["date"] == "2027-01-04"
        draft = '<script type="application/ld+json">{"@type":"BlogPosting","author":{"@type":"Person"}}</script>'
        parity = rpc("tools/call", {"name": "check_translation_parity", "arguments": {
            "source": draft, "translated": draft.replace('"author"', '"publisher"'),
        }}, token=read_token)
        assert parity["structuredContent"]["schema_type_shape_changed"]
        chart = ('<figure class="blog-chart"><svg><title>Measured result</title>'
                 '<rect width="12" height="7"/></svg></figure>')
        parity = rpc("tools/call", {"name": "check_translation_parity", "arguments": {
            "source": f"# Measurements\n\n{chart}", "translated": "# Mesures",
        }}, token=read_token)
        assert parity["structuredContent"]["changed_structure"] == ["charts"]
        changed_plot = chart.replace('width="12"', 'width="19"').replace("Measured result", "Résultat mesuré")
        parity = rpc("tools/call", {"name": "check_translation_parity", "arguments": {
            "source": chart, "translated": changed_plot,
        }}, token=read_token)
        assert parity["structuredContent"]["changed_structure"] == ["charts"]
        measured = chart.replace("<svg>", '<svg data-blog-chart-values="[[1.5,2.4]]">')
        parity = rpc("tools/call", {"name": "check_translation_parity", "arguments": {
            "source": measured, "translated": measured.replace("[[1.5,2.4]]", "[[3,4.8]]"),
        }}, token=read_token)
        assert parity["structuredContent"]["changed_structure"] == ["charts"]
        write_result = rpc("tools/call", {"name": "delete_delivery", "arguments": args}, token=read_token)
        assert 'error="insufficient_scope"' in write_result["_meta"]["mcp/www_authenticate"][0]

        owner = JWTVerifier(CONFIG).verify(read_token).owner
        store = JobStore(database)
        assert store.reserve(args["job_id"], args["job_token"], owner=owner)[0] == "reserved"
        store.finish(args["job_id"], {"status": "verified"}, time.time() + 60, b"archive")
        other = issue_token(claims={"sub": "editor-b"})
        assert rpc("tools/call", read_call, token=other)["structuredContent"]["status"] == "not_found"
        report = rpc("tools/call", read_call, token=read_token)["structuredContent"]
        assert report["artifact_url"] == f"{CONFIG.origin}/artifacts/{args['job_id']}"

        link = rpc("tools/call", {"name": "create_download_link", "arguments": args}, token=read_token)
        url = link["structuredContent"]["download_url"]
        assert url.startswith(f"{CONFIG.origin}/artifacts/")
        assert client.get(url).content == b"archive"
        wrong_headers = {"Authorization": f"Bearer {other}", "X-Blog-Job-Token": args["job_token"]}
        assert client.get(report["artifact_url"], headers=wrong_headers).status_code == 404


def test_platform_draft_export_downloads_exact_bytes_and_preserves_ownership(tmp_path, issue_token):
    database = tmp_path / "jobs.sqlite3"
    editor = issue_token("blog:read blog:write")
    reader = issue_token("blog:read")
    other = issue_token("blog:read blog:write", claims={"sub": "editor-b"})
    arguments = {"platform": "ghost", "draft": {
        "slug": "guide", "title": "Guide de rédaction", "locale": "fr-CA", "body": "# Brouillon\n\nTexte approuvé.",
    }}
    submission = {**arguments, "idempotency_key": "fixture-draft-export"}

    def app():
        return create_app(("unused",), OPERATOR_TOKEN, 8765, database, oauth_config=CONFIG)

    def call(client, name, token, **parameters):
        response = client.post("/mcp", headers={
            "Accept": "application/json, text/event-stream", "Authorization": f"Bearer {token}",
        }, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                 "params": {"name": name, "arguments": parameters}})
        assert response.status_code == 200
        return response.json()["result"]

    export_tool = "export_blog_platform_draft"
    with TestClient(app(), base_url=CONFIG.origin) as client:
        expected = call(client, "format_blog_platform_draft", reader, **arguments)["structuredContent"]
        assert call(client, export_tool, reader, **submission)["isError"]
        result = call(client, export_tool, editor, **submission)["structuredContent"]
        assert result["status"] == "platform_draft_ready"
        private = {field: result[field] for field in ("job_id", "job_token")}
        modified = {**submission, "draft": {**submission["draft"], "title": "Autre version"}}
        assert call(client, export_tool, editor, **modified)["structuredContent"]["status"] == "conflict"
        assert call(client, "get_delivery", other, **private)["structuredContent"]["status"] == "not_found"
        assert call(client, "create_download_link", other, **private)["structuredContent"]["status"] == "not_found"

    with TestClient(app(), base_url=CONFIG.origin) as restarted:
        replayed = call(restarted, export_tool, editor, **submission)["structuredContent"]
        assert replayed["replayed"] and all(replayed[field] == value for field, value in private.items())
        report = call(restarted, "get_delivery", reader, **private)["structuredContent"]
        assert report["job_kind"] == "platform_draft" and "repair" not in report
        link = call(restarted, "create_download_link", reader, **private)["structuredContent"]["download_url"]
        archive = restarted.get(link)
        assert archive.status_code == 200 and archive.headers["Cache-Control"] == "no-store"
        assert "blog-platform-draft.zip" in archive.headers["Content-Disposition"]
        assert sha256(archive.content) == report["archive_sha256"]
        with ZipFile(BytesIO(archive.content)) as exported:
            assert set(exported.namelist()) == {expected["filename"], "draft-export.json"}
            content = exported.read(expected["filename"])
            manifest = json.loads(exported.read("draft-export.json"))
        assert content == expected["content"].encode("utf-8")
        assert manifest["sha256"] == report["sha256"] == sha256(content)
        assert manifest["editorial_metadata"] == expected["editorial_metadata"]
        assert json.loads(content)["posts"][0]["status"] == "draft"
        assert call(restarted, "delete_delivery", editor, **private)["structuredContent"]["status"] == "deleted"
        assert restarted.get(link).status_code == 404


def test_platform_file_export_preserves_source_evidence_and_replays_without_fetching(tmp_path, issue_token, monkeypatch):
    header = b"title: Original title\r\ncustom_section: feature\r\n"
    source = b"\xef\xbb\xbf---\r\n" + header + b"---\r\n\r\n# Texte approuv\xc3\xa9\r\n"
    original_digest = sha256(b"# Approved source draft\r\n")
    fetched = []

    def fetch(_self, file, maximum):
        assert maximum >= len(source)
        fetched.append(file.download_url)
        return source

    monkeypatch.setattr("server.mcp_delivery.Attachments.fetch", fetch)
    app = create_app(("unused",), OPERATOR_TOKEN, 8765, tmp_path / "jobs.sqlite3", oauth_config=CONFIG,
                     attachment_hosts=["review-files.example.org"])
    editor = issue_token("blog:read blog:write")
    reader = issue_token("blog:read")
    tool = "export_blog_platform_draft_file"

    with TestClient(app, base_url=CONFIG.origin) as client:
        def rpc(method, params, token):
            result = client.post("/mcp", headers={
                "Accept": "application/json, text/event-stream", "Authorization": f"Bearer {token}",
            }, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            assert result.status_code == 200
            return result.json()["result"]

        def call(name, credential, arguments):
            return rpc("tools/call", {"name": name, "arguments": arguments}, credential)

        advertised = next(item for item in rpc("tools/list", {}, editor)["tools"] if item["name"] == tool)
        assert advertised["_meta"]["openai/fileParams"] == ["markdown_file"]
        old_url = "https://review-files.example.org/draft?token=first"
        translation = {"group_id": "guide", "source_locale": "en",
                       "variants": [{"locale": "en", "url": "https://example.com/guide"},
                                    {"locale": "fr-CA", "url": "https://example.com/fr/guide"}]}
        payload = {"platform": "astro", "metadata": {"slug": "guide", "title": "Approved title", "locale": "fr-CA",
                                                     "translation_group": translation,
                                                     "translation_source_sha256": original_digest},
                   "markdown_file": {"file_id": "fixture-draft", "download_url": old_url},
                   "expected_source_sha256": sha256(source), "idempotency_key": "attachment-export-1"}
        assert call(tool, reader, payload)["isError"]
        assert not fetched
        bad_digest = {**payload, "expected_source_sha256": "0" * 64}
        rejected = call(tool, editor, bad_digest)["structuredContent"]
        assert rejected["status"] == "input_error" and "approved SHA-256" in rejected["message"]

        result = call(tool, editor, payload)["structuredContent"]
        assert result["status"] == "platform_draft_ready" and result["source_sha256"] == sha256(source)
        job = {field: result[field] for field in ("job_id", "job_token")}
        refreshed = {**payload, "markdown_file": {**payload["markdown_file"],
                     "download_url": "https://review-files.example.org/draft?token=second"}}
        recovered = call(tool, editor, refreshed)["structuredContent"]
        assert recovered["replayed"] and recovered["job_id"] == job["job_id"]
        replaced = {**payload, "markdown_file": {**payload["markdown_file"], "file_id": "other-file"}}
        assert call(tool, editor, replaced)["structuredContent"]["status"] == "conflict"
        revised_source = {**payload, "metadata": {**payload["metadata"], "translation_source_sha256": "f" * 64}}
        assert call(tool, editor, revised_source)["structuredContent"]["status"] == "conflict"
        assert fetched == [old_url, old_url]

        link = call("create_download_link", reader, job)["structuredContent"]["download_url"]
        response = client.get(link)
        assert response.status_code == 200
        with ZipFile(BytesIO(response.content)) as archive:
            manifest = json.loads(archive.read("draft-export.json"))
            assert manifest["source_sha256"] == sha256(source)
            assert archive.read(manifest["source_frontmatter_file"]) == header
            platform_file = archive.read(result["filename"])
        assert b"title: Approved title" in platform_file and b"custom_section" not in platform_file
        assert platform_file.endswith("# Texte approuvé\n".encode("utf-8"))
        assert manifest["sha256"] == sha256(platform_file)
        assert manifest["editorial_metadata"]["sourceHash"] == original_digest != manifest["source_sha256"]
        assert manifest["editorial_metadata"]["translationHash"] == sha256("\n# Texte approuvé\n".encode("utf-8"))


def test_cluster_attachments_record_and_check_exact_saved_bytes(tmp_path, issue_token, monkeypatch):
    content = b"\xef\xbb\xbf# Compost\r\n"
    fetched = []

    def fetch(self, file, maximum):
        fetched.append(file.file_id)
        return content

    monkeypatch.setattr("server.attachments.Attachments.fetch", fetch)
    app = create_app(("not-invoked",), OPERATOR_TOKEN, 8765, tmp_path / "jobs.sqlite3", oauth_config=CONFIG,
                     attachment_hosts=["attachments.example.org"])
    with TestClient(app, base_url=CONFIG.origin) as client:
        def call(name, arguments, scope="blog:read"):
            response = client.post("/mcp", headers={"Accept": "application/json, text/event-stream",
                                   "Authorization": f"Bearer {issue_token(scope)}"}, json={
                                       "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                       "params": {"name": name, "arguments": arguments},
                                   })
            assert response.status_code == 200
            return response.json()["result"]

        plan = {
            "seed_keyword": "compost", "pillar": {"id": "P", "title": "Compost", "primary_keyword": "compost"},
            "clusters": [{"name": "Setup", "intent": "select", "posts": [
                {"id": "A", "title": "Choose a bin", "primary_keyword": "compost bin"},
            ]}],
        }
        file = {"download_url": "https://attachments.example.org/pillar", "file_id": "pillar"}
        record_args = {"plan": plan, "post_id": "P", "markdown_file": file}
        assert call("record_cluster_draft_file", record_args, "blog:write")["isError"]
        assert not fetched
        recorded = call("record_cluster_draft_file", record_args)["structuredContent"]
        inspect_args = {"plan": plan, "checkpoint": recorded["checkpoint"], "markdown_files": [file],
                        "post_ids_by_file_id": {"pillar": "P"}}
        result = call("inspect_topic_cluster_files", inspect_args)["structuredContent"]
        assert result["draft_checks"][0]["status"] == "matches" and result["next_post"]["id"] == "A"
        content = b"# Compost\n"
        result = call("inspect_topic_cluster_files", inspect_args)["structuredContent"]
        assert result["draft_checks"][0]["status"] == "differs"
        assert result["checkpoint"] == recorded["checkpoint"]
        assert fetched == ["pillar"] * 3
        invalid = {**inspect_args, "post_ids_by_file_id": {"pillar": "unknown"}}
        assert call("inspect_topic_cluster_files", invalid)["structuredContent"]["status"] == "input_error"
        assert fetched == ["pillar"] * 3
        previous = recorded["checkpoint"]["drafts"][0]["markdown_sha256"]
        revision_args = {**record_args, "checkpoint": recorded["checkpoint"], "expected_previous_sha256": previous}
        revised = call("record_cluster_draft_file", revision_args)["structuredContent"]
        assert revised["draft_revision"]["previous_sha256"] == previous
        assert revised["draft_revision"]["current_sha256"] != previous
        result = call("inspect_topic_cluster_files", {**inspect_args, "checkpoint": revised["checkpoint"]})
        assert result["structuredContent"]["draft_checks"][0]["status"] == "matches"
        pause_args = {"plan": plan, "checkpoint": revised["checkpoint"],
                      "pause": {"post_id": "A", "reason": "Review feedback needs attention."}}
        assert call("pause_topic_cluster", pause_args, "blog:write")["isError"]
        paused = call("pause_topic_cluster", pause_args)["structuredContent"]
        assert paused["next_post"] is None
        before = list(fetched)
        blocked_args = {**record_args, "post_id": "A", "checkpoint": paused["checkpoint"]}
        assert call("record_cluster_draft_file", blocked_args)["structuredContent"]["status"] == "input_error"
        assert fetched == before
        resume_args = {"plan": plan, "checkpoint": paused["checkpoint"], "post_id": "A"}
        assert call("resume_topic_cluster", resume_args, "blog:write")["isError"]
        resumed = call("resume_topic_cluster", resume_args)["structuredContent"]
        assert resumed["checkpoint"] == revised["checkpoint"] and resumed["next_post"]["id"] == "A"
        setup = call("record_cluster_draft", {
            "plan": plan, "checkpoint": resumed["checkpoint"], "post_id": "A", "markdown": "# Bin",
            "public_url": "https://example.com/bin",
        })["structuredContent"]
        content = b"# Compost\n\n[Choose a bin](https://example.com/bin)"
        linked = call("record_cluster_draft_file", {
            **record_args, "checkpoint": setup["checkpoint"],
            "expected_previous_sha256": revised["draft_revision"]["current_sha256"],
        })["structuredContent"]
        result = call("inspect_topic_cluster_files", {**inspect_args, "checkpoint": linked["checkpoint"]})
        pillar_link = next(row for row in result["structuredContent"]["link_checks"] if row["from"] == "P")
        assert pillar_link["status"] == "present"
        assert all(row["from"] != "P" for row in result["structuredContent"]["link_review_queue"])


def test_hosted_locale_attachments_match_by_file_id_and_require_read_scope(tmp_path, issue_token, monkeypatch):
    en = "https://site.example.org/en/guide"
    fr = "https://site.example.org/fr/guide"
    body = {
        "en": (f'<head><link rel="canonical" href="{en}"><link rel="alternate" hreflang="en" href="{en}">'
               f'<link rel="alternate" hreflang="fr" href="{fr}"></head>').encode("utf-8-sig"),
        "fr": (f'<head><link rel="canonical" href="{fr}">'
               f'<link rel="alternate" hreflang="fr" href="{fr}"></head>').encode(),
    }
    fetched = []

    def fetch(self, file, maximum):
        fetched.append((file.file_id, maximum))
        return body[file.file_id]

    monkeypatch.setattr("server.attachments.Attachments.fetch", fetch)
    app = create_app(("not-invoked",), OPERATOR_TOKEN, 8765, tmp_path / "jobs.sqlite3", oauth_config=CONFIG,
                     attachment_hosts=["attachments.example.org"])
    with TestClient(app, base_url=CONFIG.origin) as client:
        def rpc(method, params, token=None):
            headers = {"Accept": "application/json, text/event-stream"}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            response = client.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": method, "params": params,
            })
            assert response.status_code == 200
            return response.json()["result"]

        name = "inspect_translation_group_files"
        listed = next(tool for tool in rpc("tools/list", {})["tools"] if tool["name"] == name)
        assert listed["_meta"]["openai/fileParams"] == ["html_files"]
        assert listed["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
        schema = listed["inputSchema"]
        assert schema["properties"]["html_files"]["items"]["$ref"] == "#/$defs/HostFile"
        files = [{"download_url": f"https://attachments.example.org/{key}", "file_id": key} for key in ("fr", "en")]
        args = {
            "group": {"group_id": "guide", "source_locale": "en",
                      "variants": [{"locale": "en", "url": en}, {"locale": "fr", "url": fr}]},
            "html_files": files, "page_urls_by_file_id": {"en": en, "fr": fr},
        }

        def audit(arguments, scope="blog:read"):
            return rpc("tools/call", {"name": name, "arguments": arguments}, issue_token(scope=scope))

        assert audit(args, "blog:write")["isError"]
        for invalid in ({**args, "page_urls_by_file_id": {"fr": en}},
                        {**args, "page_urls_by_file_id": {"fr": en, "en": en}}):
            assert audit(invalid)["structuredContent"]["status"] == "input_error"
        assert fetched == []
        result = audit(args)["structuredContent"]
        assert result["snapshot_pages"] == {"en": en, "fr": fr}
        assert [(item["locale"], item["issue"], item["alternate"]) for item in result["findings"]] == [
            ("fr", "missing_alternate", "en"),
        ]
        assert fetched == [("fr", MAX_SNAPSHOT_BYTES), ("en", MAX_SNAPSHOT_BYTES)]
        body["fr"] = b"\xff"
        assert audit(args)["structuredContent"]["status"] == "input_error"

        locales = ("en", "fr", "de", "nl", "it")
        urls = {locale: f"https://site.example.org/{locale}/guide" for locale in locales}
        body.update({locale: b"<head></head>".ljust(MAX_SNAPSHOT_BYTES) for locale in locales})
        batch = {
            "group": {"group_id": "guide", "source_locale": "en",
                      "variants": [{"locale": locale, "url": urls[locale]} for locale in locales]},
            "html_files": [{"download_url": f"https://attachments.example.org/{key}", "file_id": key}
                           for key in locales],
            "page_urls_by_file_id": urls,
        }
        fetched.clear()
        result = audit(batch)["structuredContent"]
        assert result["status"] == "input_error" and "1 MiB" in result["message"]
        assert fetched == [(locale, MAX_SNAPSHOT_BYTES) for locale in locales[:4]]

        markdown_tool = "inspect_translation_coverage_files"
        listed = next(tool for tool in rpc("tools/list", {})["tools"] if tool["name"] == markdown_tool)
        assert listed["_meta"]["openai/fileParams"] == ["markdown_files"]
        assert listed["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
        body.update({
            "en": b"---\ntranslationGroupId: guide\nsourceLanguage: en\nlang: en\n---\n# Guide",
            "fr": b"\xef\xbb\xbf---\ntranslationGroupId: guide\nsourceLanguage: en\nlang: fr\n---\n# Guide",
        })
        call = {"name": markdown_tool, "arguments": {
            "markdown_files": files, "expected_locales": ["fr", "de"], "complete_inventory": True,
        }}
        fetched.clear()
        assert rpc("tools/call", call, issue_token(scope="blog:write"))["isError"]
        assert not fetched
        coverage = rpc("tools/call", call, issue_token())["structuredContent"]
        assert coverage["summary"] == {"expected_translations": 2, "url_supplied": 0, "url_pending": 1, "missing": 1}
        revision, = coverage["revision_checks"]
        assert revision["translations"]["fr"]["source_revision"] == "unrecorded"
        assert revision["translations"]["fr"]["translation_body"] == "unrecorded"

        sitemap_tool = "inspect_translation_sitemap_files"
        listed = next(tool for tool in rpc("tools/list", {})["tools"] if tool["name"] == sitemap_tool)
        assert listed["_meta"]["openai/fileParams"] == ["sitemap_files"]
        assert listed["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
        body["en"] = (f'<urlset xmlns:xhtml="http://www.w3.org/1999/xhtml"><url><loc>{en}</loc>'
                      f'<xhtml:link rel="alternate" hreflang="en" href="{en}"/>'
                      f'<xhtml:link rel="alternate" hreflang="fr" href="{fr}"/></url></urlset>').encode()
        call = {"name": sitemap_tool, "arguments": {"group": args["group"], "sitemap_files": [files[1]]}}
        fetched.clear()
        assert rpc("tools/call", call, issue_token(scope="blog:write"))["isError"]
        assert not fetched
        result = rpc("tools/call", call, issue_token())["structuredContent"]
        assert result["sitemap_pages"] == {"en": en}
        assert any(item["issue"] == "alternates_unverified" and item["locale"] == "fr" for item in result["findings"])


def test_approved_site_tool_is_exposed_only_with_operator_hosts_and_requires_read_scope(tmp_path, issue_token,
                                                                                       monkeypatch):
    observed = []

    def inspect(reader, inventory, approved_urls):
        observed.append((reader.hosts, inventory.origin, approved_urls))
        return {"status": "ok"}

    monkeypatch.setattr("server.site_reader.ApprovedSiteReader.inspect", inspect)
    app = create_app(("fixture",), OPERATOR_TOKEN, 8765, tmp_path / "jobs.sqlite3", oauth_config=CONFIG,
                     audit_hosts=["site.example.org"])
    with TestClient(app, base_url=CONFIG.origin) as client:
        def rpc(method, params=None, token=None):
            headers = {"Accept": "application/json, text/event-stream"}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            return client.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {},
            }).json()["result"]

        name = "inspect_approved_blog_pages"
        tool = next(item for item in rpc("tools/list")["tools"] if item["name"] == name)
        assert tool["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
        assert tool["annotations"]["readOnlyHint"] and tool["annotations"]["openWorldHint"]
        url = "https://site.example.org/a"
        params = {"name": name, "arguments": {"inventory": {"origin": "https://site.example.org",
                  "pages": [{"url": url}]}, "approved_urls": [url]}}
        assert rpc("tools/call", params, issue_token(scope="blog:write"))["isError"]
        assert not observed
        assert rpc("tools/call", params, issue_token())["structuredContent"]["status"] == "ok"
        assert observed == [({"site.example.org"}, "https://site.example.org", [url])]


def test_hosted_google_tools_use_only_the_callers_configured_provider_grant(tmp_path, issue_token, monkeypatch):
    token = issue_token()
    owner = JWTVerifier(CONFIG).verify(token).owner
    grants = GoogleGrants(tmp_path, Fernet.generate_key())
    grant = Grant(owner=owner, provider="search-console", client_id="fixture",
                  client_secret="fixture-secret", refresh_token="fixture-refresh")
    write_grant(grant_path(tmp_path, owner, "search-console"), grant, grants.encryption)

    def refresh(credentials, _transport):
        credentials.token = "google-fixture-token"

    monkeypatch.setattr("server.google_grants.Credentials.refresh", refresh)
    seen = []

    def search(_client, request, provider_token):
        seen.append((request.property, provider_token))
        return {"status": "ok", "rows": []}

    monkeypatch.setattr("server.mcp_delivery.search_report", search)
    app = create_app(("fixture",), OPERATOR_TOKEN, 8765, tmp_path / "jobs.sqlite3", oauth_config=CONFIG,
                     google_grants=grants)
    with TestClient(app, base_url=CONFIG.origin) as client:
        def call(name, property_id, credential):
            headers = {"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {credential}"}
            result = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": name, "arguments": {"request": {
                    "property": property_id, "start": "2025-02-01", "end": "2025-02-14",
                }}}})
            return result.json()["result"]

        other = issue_token(claims={"sub": "editor-b"})
        assert call("read_search_console_report", "sc-domain:example.com", other)["structuredContent"]["status"] == "google_not_connected"
        assert call("read_ga4_report", "1234", token)["structuredContent"]["status"] == "google_not_connected"
        assert call("read_search_console_report", "sc-domain:example.com", issue_token("blog:write"))["isError"]
        assert call("read_search_console_report", "sc-domain:example.com", token)["structuredContent"]["status"] == "ok"
    assert seen == [("sc-domain:example.com", "google-fixture-token")]


def test_hosted_personal_notebook_uses_caller_readonly_grant(tmp_path, issue_token, monkeypatch):
    caller = issue_token()
    owner = JWTVerifier(CONFIG).verify(caller).owner
    grants = GoogleGrants(tmp_path, Fernet.generate_key())
    provider = "gemini-notebook-personal"
    grant = Grant(owner=owner, provider=provider, client_id="fixture",
                  client_secret="fixture-secret", refresh_token="fixture-refresh")
    write_grant(grant_path(tmp_path, owner, provider), grant, grants.encryption)
    seen = []

    def refresh(credentials, _transport):
        assert credentials.scopes == ["https://www.googleapis.com/auth/notebook.readonly"]
        credentials.token = "personal-notebook-token"

    def read(_client, request, token, *, quota_project):
        seen.append((request.notebook_id, token, quota_project))
        return {"status": "ok", "sources": []}

    def inventory(_client, request, token, *, quota_project):
        seen.append((request.visibility, token, quota_project))
        return {"status": "ok", "notebooks": [{"id": "notebook-a", "title": "Research"}]}

    monkeypatch.setattr("server.google_grants.Credentials.refresh", refresh)
    monkeypatch.setattr("server.mcp_delivery.read_personal_notebook_sources", read)
    monkeypatch.setattr("server.mcp_delivery.list_personal_notebooks", inventory)
    app = create_app(("fixture",), OPERATOR_TOKEN, 8765, tmp_path / "jobs.sqlite3", oauth_config=CONFIG,
                     google_grants=grants, notebook_personal_quota_project="fixture-project")
    tool_name = "read_gemini_notebook_personal_sources"
    list_tool = "list_gemini_notebooks_personal"
    with TestClient(app, base_url=CONFIG.origin) as client:
        def rpc(method, params, token):
            response = client.post("/mcp", headers={"Accept": "application/json, text/event-stream",
                                                   "Authorization": f"Bearer {token}"}, json={
                "jsonrpc": "2.0", "id": 1, "method": method, "params": params,
            })
            return response.json()["result"]

        tools = {tool["name"]: tool for tool in rpc("tools/list", {}, caller)["tools"]}
        assert "read_gemini_notebook" not in tools
        other = issue_token(claims={"sub": "editor-b"})
        payloads = {list_tool: {"visibility": "shared"}, tool_name: {"notebook_id": "notebook-a"}}
        for name, payload in payloads.items():
            assert tools[name]["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
            assert "fixture-project" not in str(tools[name])
            call = {"name": name, "arguments": {"request": payload}}
            assert rpc("tools/call", call, issue_token("blog:write"))["isError"]
            assert rpc("tools/call", call, other)["structuredContent"]["status"] == "google_not_connected"
            assert rpc("tools/call", call, caller)["structuredContent"]["status"] == "ok"
    assert seen == [("shared", "personal-notebook-token", "fixture-project"),
                    ("notebook-a", "personal-notebook-token", "fixture-project")]


def test_key_enabled_google_tools_require_mcp_read_scope_and_hide_server_keys(tmp_path, issue_token, monkeypatch):
    def performance(_client, request, key):
        assert str(request.url) == "https://example.com/guide"
        assert key == "fixture-pagespeed-key"
        return {"status": "ok", "source": "lighthouse_lab"}

    monkeypatch.setattr("server.mcp_delivery.pagespeed", performance)
    app = create_app(("fixture",), OPERATOR_TOKEN, 8765, tmp_path / "jobs.sqlite3", oauth_config=CONFIG,
                     pagespeed_key="fixture-pagespeed-key")
    with TestClient(app, base_url=CONFIG.origin) as client:
        envelope = {"jsonrpc": "2.0", "id": 1}
        accept = {"Accept": "application/json, text/event-stream"}
        listing = client.post("/mcp", headers=accept, json={**envelope, "method": "tools/list", "params": {}}).json()
        tools = {tool["name"]: tool for tool in listing["result"]["tools"]}
        assert "read_crux" not in tools
        assert "fixture-pagespeed-key" not in str(tools["measure_pagespeed"])
        assert tools["measure_pagespeed"]["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
        body = {**envelope, "method": "tools/call", "params": {
            "name": "measure_pagespeed", "arguments": {"request": {"url": "https://example.com/guide"}},
        }}
        denied = client.post("/mcp", headers={**accept, "Authorization": f"Bearer {issue_token('blog:write')}"},
                             json=body).json()
        assert denied["result"]["isError"]
        permitted = client.post("/mcp", headers={**accept, "Authorization": f"Bearer {issue_token()}"},
                                json=body).json()
        assert permitted["result"]["structuredContent"]["source"] == "lighthouse_lab"

        assert tools["view_google_quotas"]["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
        quota_call = {**body, "params": {"name": "view_google_quotas", "arguments": {"request": {"service": "crux"}}}}
        denied = client.post("/mcp", headers={**accept, "Authorization": f"Bearer {issue_token('blog:write')}"},
                             json=quota_call).json()
        assert denied["result"]["isError"]
        allowed = client.post("/mcp", headers={**accept, "Authorization": f"Bearer {issue_token()}"},
                              json=quota_call).json()["result"]["structuredContent"]
        assert allowed["provider_requests_made"] == 0 and "crux" in allowed["services"]


def test_keyword_history_requires_scope_confirmation_and_the_callers_ads_grant(tmp_path, issue_token, monkeypatch):
    token = issue_token()
    owner = JWTVerifier(CONFIG).verify(token).owner
    grants = GoogleGrants(tmp_path, Fernet.generate_key())
    grant = Grant(owner=owner, provider="google-ads", client_id="ads-client",
                  client_secret="fixture-secret", refresh_token="fixture-refresh")
    write_grant(grant_path(tmp_path, owner, "google-ads"), grant, grants.encryption)
    monkeypatch.setattr("server.google_grants.Credentials.refresh", lambda cred, _: setattr(cred, "token", "ads-grant"))
    seen = []

    def history(_client, request, provider_token, developer_token):
        seen.append((request.keywords, provider_token, developer_token))
        return {"status": "ok"}

    monkeypatch.setattr("server.mcp_delivery.keyword_history", history)
    app = create_app(("fixture",), OPERATOR_TOKEN, 8765, tmp_path / "jobs.sqlite3", oauth_config=CONFIG,
                     google_grants=grants, enable_ads_keyword_ideas=True, ads_developer_token="ads-dev-token")
    with TestClient(app, base_url=CONFIG.origin) as client:
        def call(credential, confirmed):
            headers = {"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {credential}"}
            return client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "read_google_keyword_history", "arguments": {"request": {
                    "customer_id": "1234567890", "language_id": "1000", "keywords": ["Markdown headings"],
                    "confirm_quota_use": confirmed,
                }}}}).json()["result"]

        assert call(issue_token("blog:write"), True)["isError"]
        assert call(token, False)["isError"]
        other = issue_token(claims={"sub": "editor-b"})
        assert call(other, True)["structuredContent"]["status"] == "google_not_connected"
        assert call(token, True)["structuredContent"]["status"] == "ok"
    assert seen == [(["Markdown headings"], "ads-grant", "ads-dev-token")]


def test_stock_search_is_read_scoped_and_unsplash_tracking_requires_write(tmp_path, issue_token, monkeypatch):
    seen = []

    def search(_client, request, key, app):
        seen.append(("search", request.provider, key, app))
        return []

    def record(_client, request, key, app):
        seen.append(("record", request.photo_id, key, app))
        return {"status": "ok", "selection_tracked": True}

    monkeypatch.setattr("server.mcp_delivery.find_candidates", search)
    monkeypatch.setattr("server.mcp_delivery.record_unsplash_use", record)
    app = create_app(("fixture",), OPERATOR_TOKEN, 8765, tmp_path / "jobs.sqlite3", oauth_config=CONFIG,
                     unsplash_access_key="unsplash-fixture-key", unsplash_app_name="sample-app")
    with TestClient(app, base_url=CONFIG.origin) as client:
        def call(name, request, scope):
            headers = {"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {issue_token(scope)}"}
            return client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": name, "arguments": {"request": request}}}).json()["result"]

        lookup = {"provider": "unsplash", "query": "bridge"}
        selection = {"photo_id": "photo_123", "confirm_photo_use": True}
        assert call("search_stock_hero_images", lookup, "blog:write")["isError"]
        unavailable = call("search_stock_hero_images", lookup | {"provider": "pexels"}, "blog:read")["structuredContent"]
        assert unavailable["status"] == "stock_provider_unavailable" and unavailable["configured_providers"] == ["unsplash"]
        result = call("search_stock_hero_images", lookup, "blog:read")["structuredContent"]
        assert result["provider_url"].endswith("?utm_source=sample-app&utm_medium=referral")
        assert call("record_unsplash_hero_use", selection, "blog:read")["isError"]
        assert call("record_unsplash_hero_use", selection | {"confirm_photo_use": False}, "blog:write")["isError"]
        assert call("record_unsplash_hero_use", selection, "blog:write")["structuredContent"]["selection_tracked"]
    assert seen == [("search", "unsplash", "unsplash-fixture-key", "sample-app"),
                    ("record", "photo_123", "unsplash-fixture-key", "sample-app")]


def test_performance_report_private_download_and_retry(tmp_path, issue_token):
    app = create_app(("fixture",), OPERATOR_TOKEN, 8765, tmp_path / "jobs.sqlite3", oauth_config=CONFIG)
    owner = issue_token("blog:read blog:write")
    other = issue_token("blog:read blog:write", claims={"sub": "editor-b"})
    plan = {"title": "Performance update", "report_type": "cwv-audit", "include_pdf": False,
            "crux": [{"status": "no_field_record", "source": "crux_field", "granularity": "page",
                      "requested_url": "https://example.com/", "device": "all", "periods": [], "metrics": {}}]}
    submission = {"report": plan, "idempotency_key": "test-performance-report"}
    with TestClient(app, base_url=CONFIG.origin) as client:
        def call(name, args, credential=owner):
            headers = {"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {credential}"}
            return client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": name, "arguments": args}}).json()["result"]

        assert call("export_google_performance_report", submission, issue_token())["isError"]
        started = call("export_google_performance_report", submission)["structuredContent"]
        ids = {key: started[key] for key in ("job_id", "job_token")}
        replay = call("export_google_performance_report", submission)["structuredContent"]
        assert replay["replayed"] and replay["job_id"] == ids["job_id"]
        changed = {**submission, "report": {**plan, "title": "Different report"}}
        assert call("export_google_performance_report", changed)["structuredContent"]["status"] == "conflict"
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            status = call("get_delivery", ids)["structuredContent"]
            if status["status"] != "running":
                break
            time.sleep(.05)
        assert status["status"] == "performance_report_ready" and "repair" not in status
        assert call("create_download_link", ids, other)["structuredContent"]["status"] == "not_found"
        assert client.get(status["artifact_url"]).status_code == 404
        link = call("create_download_link", ids)["structuredContent"]["download_url"]
        downloaded = client.get(link)
        assert downloaded.status_code == 200
        assert downloaded.headers["content-disposition"] == 'attachment; filename="google-performance.zip"'
        with ZipFile(BytesIO(downloaded.content)) as archive:
            assert archive.namelist() == ["google-performance.html"]
            assert b"No field record was returned for this scope." in archive.read(archive.namelist()[0])
        assert call("delete_delivery", ids)["structuredContent"]["status"] == "deleted"
        assert client.get(link).status_code == 404


def test_paid_media_archive_has_distinct_verdict_and_private_download(tmp_path, issue_token, monkeypatch):
    invoked = []

    def generate(_client, key, plan, reference):
        assert key == "fixture-12345678"
        assert reference is None
        invoked.append(plan.kind)
        return "hero.jpg", b"mock image data"

    monkeypatch.setattr("server.media_export._hero", generate)
    app = create_app(("fixture",), OPERATOR_TOKEN, 8765, tmp_path / "jobs.sqlite3", oauth_config=CONFIG,
                     media_key="fixture-12345678", media_daily_call_limit=1)
    owner = issue_token("blog:read blog:write")
    other = issue_token("blog:read blog:write", claims={"sub": "editor-b"})
    with TestClient(app, base_url=CONFIG.origin) as client:
        def call(name, params, token=owner):
            headers = {"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {token}"}
            return client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": name, "arguments": params}}).json()["result"]

        def wait_for_result(ids, token=owner):
            deadline = time.monotonic() + 4
            while True:
                status = call("get_delivery", ids, token)["structuredContent"]
                if status["status"] != "running" or time.monotonic() >= deadline:
                    return status
                time.sleep(.025)

        plan = {"kind": "hero", "revision_sha256": "a" * 64, "prompt": "Use a patterned cover", "alt": "Patterned cover",
                "model": "gemini-3.1-flash-lite-image"}
        prepared = call("prepare_blog_media", {"plan": plan})["structuredContent"]
        assert prepared["daily_call_limit"] == 1 and not invoked
        approval = prepared["approval_sha256"]
        payload = {"plan": plan, "approval": approval}
        denied = call("generate_blog_media", payload, issue_token())
        assert denied["isError"] and not invoked
        changed = call("generate_blog_media", {**payload, "approval": "b" * 64})["structuredContent"]
        assert changed["status"] == "input_error" and not invoked
        started = call("generate_blog_media", payload)["structuredContent"]
        ids = {key: started[key] for key in ("job_id", "job_token")}
        status = wait_for_result(ids)
        assert status["status"] == "media_ready" and "repair" not in status
        replay = call("generate_blog_media", payload)["structuredContent"]
        assert replay["replayed"] and replay["job_id"] == ids["job_id"] and len(invoked) == 1
        assert call("create_download_link", ids, other)["structuredContent"]["status"] == "not_found"
        download = call("create_download_link", ids)["structuredContent"]["download_url"]
        response = client.get(download)
        assert response.headers["Content-Disposition"] == 'attachment; filename="blog-media.zip"'
        with ZipFile(BytesIO(response.content)) as archive:
            assert archive.read("hero.jpg") == b"mock image data"
        assert call("delete_delivery", ids)["structuredContent"]["status"] == "deleted"

        second = call("generate_blog_media", payload, other)["structuredContent"]
        second_ids = {key: second[key] for key in ("job_id", "job_token")}
        refused = wait_for_result(second_ids, other)
        assert refused["status"] == "media_failed" and refused["code"] == "daily_call_limit"
        assert refused["reset_at"].endswith("T00:00:00+00:00")
        assert len(invoked) == 1


@pytest.mark.parametrize("rewrite", [False, True])
def test_verified_delivery_handoff_requires_owned_hero_and_original(tmp_path, issue_token, monkeypatch, rewrite):
    import base64
    import hmac
    from io import BytesIO
    from zipfile import ZipFile

    from server.delivery_core import DeliveryInput, json_bytes, sha256
    from server.job_store import token_digest

    database = tmp_path / "jobs.sqlite3"
    def app():
        return create_app(("fixture",), OPERATOR_TOKEN, 8765, database, oauth_config=CONFIG)

    token = issue_token("blog:read blog:write")
    owner = JWTVerifier(CONFIG).verify(token).owner
    revision = "# Approved draft\n"
    image = b"fixture image"
    buffer = BytesIO()
    with ZipFile(buffer, "w") as bundle:
        bundle.writestr("hero.jpg", image)
        bundle.writestr("media.json", json_bytes({
            "kind": "hero", "filename": "hero.jpg", "credit": "AI-generated",
            "revision_sha256": sha256(revision.encode()), "asset_sha256": sha256(image),
        }))
    started = []

    def verify(draft, _reviewer, *, baseline, **_options):
        started.append((draft, baseline))
        return {"status": "verified", "gates": []}, b"fixture archive"

    monkeypatch.setattr("server.mcp_delivery.run_worker", verify)
    with TestClient(app(), base_url=CONFIG.origin) as client:
        media_job_id = "a" * 32
        store = JobStore(database)
        assert store.reserve(media_job_id, "media-fixture", owner=owner, kind="media")[0] == "reserved"
        store.finish(media_job_id, {"status": "media_ready", "job_kind": "media"}, time.time() + 30, buffer.getvalue())
        original_digest = "c" * 64
        original_ref = {"job_id": "b" * 32, "job_token": "original-review-fixture"}
        payload = {"markdown": revision, "slug": "approved-draft", "media_job_id": media_job_id,
                   "media_job_token": "media-fixture", "hero_license": "Approved usage term",
                   "idempotency_key": "fixture-generated-hero-delivery"}

        def submit(args, user, tool="start_delivery_with_media_hero"):
            headers = {"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {user}"}
            return client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": tool, "arguments": args}}).json()[
                                   "result"]["structuredContent"]

        other = issue_token("blog:read blog:write", claims={"sub": "editor-b"})
        assert submit(payload, other)["status"] == "not_found"
        assert submit({**payload, "markdown": "# Changed draft"}, token)["status"] == "input_error"
        if rewrite:
            review = {"status": "verified", "revision_sha256": original_digest, "review": {
                "revision_sha256": original_digest, "rubric_version": RUBRIC_VERSION, "score": 97,
                "content": 29, "seo": 24, "trust": 15, "technical": 15, "citation_readiness": 14,
                "p0": [], "notes": "Synthetic original verdict",
            }}
            foreign_ref = {**original_ref, "job_id": "d" * 32}
            foreign_owner = JWTVerifier(CONFIG).verify(other).owner
            for ref, principal in ((original_ref, owner), (foreign_ref, foreign_owner)):
                assert store.reserve(ref["job_id"], ref["job_token"], owner=principal)[0] == "reserved"
                store.finish(ref["job_id"], review, time.time() + 60, b"original archive")
            assert submit({**payload, "review_baseline": foreign_ref}, token)["status"] == "not_found"
            payload["review_baseline"] = original_ref

        result = submit(payload, token)
        assert result["status"] == "running"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            saved = store.lookup(result["job_id"], result["job_token"], owner=owner)
            if saved and saved.report["status"] != "running":
                break
            time.sleep(0.02)
        assert saved is not None and saved.report["status"] == "verified"
        repeated = submit(payload, token)
        assert repeated["replayed"] and repeated["job_id"] == result["job_id"]
        legacy_payload = {**payload, "idempotency_key": "fixture-generated-hero-legacy"}
        legacy_draft = DeliveryInput(slug=payload["slug"], markdown=revision,
                                     hero_base64=base64.b64encode(image).decode(),
                                     hero_credit="AI-generated", hero_license=payload["hero_license"])
        legacy_json = (json.dumps(["rewrite", legacy_draft.model_dump(), original_ref], sort_keys=True)
                       if rewrite else legacy_draft.model_dump_json())
        access_digest = token_digest(OPERATOR_TOKEN)
        legacy_key = hmac.digest(access_digest, f"retry:{owner}\0{legacy_payload['idempotency_key']}".encode(), "sha256")
        legacy_id = "e" * 32
        legacy_token = hmac.digest(access_digest, b"job:" + legacy_id.encode() + legacy_key, "sha256").hex()
        assert store.reserve(legacy_id, legacy_token, (legacy_key, token_digest(legacy_json)), owner=owner)[0] == "reserved"
        store.finish(legacy_id, {"status": "verified"}, time.time() + 60, b"previous release archive")
        assert submit(legacy_payload, token) == {
            "replayed": True, "status": "verified", "job_id": legacy_id, "job_token": legacy_token,
        }
        media_ref = {"job_id": media_job_id, "job_token": payload["media_job_token"]}
        assert submit(media_ref, token, "delete_delivery")["status"] == "deleted"
        if rewrite:
            assert submit(original_ref, token, "delete_delivery")["status"] == "deleted"

    with TestClient(app(), base_url=CONFIG.origin) as client:
        assert submit(payload, token) == repeated
        assert submit(payload, other)["status"] == "not_found"
        assert submit({**payload, "idempotency_key": "fixture-new-after-media-deletion"}, token)["status"] == "not_found"
        assert submit({**payload, "media_job_token": "wrong"}, token)["status"] == "conflict"
        assert submit({**payload, "markdown": "# Changed draft"}, token)["status"] == "conflict"
        if rewrite:
            assert submit({**payload, "review_baseline": None}, token)["status"] == "conflict"

    (delivered, baseline), = started
    assert base64.b64decode(delivered.hero_base64) == image
    assert delivered.hero_license == "Approved usage term"
    if rewrite:
        assert baseline.model_dump() == {
            "revision_sha256": original_digest, "rubric_version": RUBRIC_VERSION, "score": 97,
        }
    else:
        assert baseline is None


@pytest.mark.parametrize("generated_hero", [False, True])
def test_rewrite_baseline_is_owned_and_survives_original_deletion_and_repair(
    tmp_path, issue_token, monkeypatch, generated_hero,
):
    database = tmp_path / "jobs.sqlite3"
    def app():
        return create_app(("fixture",), OPERATOR_TOKEN, 8765, database, oauth_config=CONFIG,
                          attachment_hosts=["attachments.example.org"])

    token = issue_token("blog:read blog:write")
    other = issue_token("blog:read blog:write", claims={"sub": "editor-b"})
    principal = JWTVerifier(CONFIG).verify(token)
    original = {"job_id": "a" * 32, "job_token": "original-fixture-token"}
    obsolete = {"job_id": "b" * 32, "job_token": "obsolete-fixture-token"}
    revision = "c" * 64
    review = {"revision_sha256": revision, "rubric_version": RUBRIC_VERSION, "score": 98,
              "content": 29, "seo": 24, "trust": 15, "technical": 15, "citation_readiness": 15,
              "p0": [], "notes": "Fixture verdict"}
    fetched = []
    baselines = []

    def fetch(_instance, file, _maximum):
        fetched.append(file.file_id)
        return b"# Rewritten draft" if file.file_id == "article" else b"synthetic hero"

    def run(_draft, _reviewer, *, baseline, **_options):
        baselines.append(baseline.model_dump())
        return {"status": "blocked", "gates": [{"gate": 4, "passed": False}]}, None

    monkeypatch.setattr("server.attachments.Attachments.fetch", fetch)
    monkeypatch.setattr("server.mcp_delivery.run_worker", run)
    attached = {
        "slug": "fixture", "hero_credit": "fixture", "hero_license": "fixture",
        "markdown_file": {"download_url": "https://attachments.example.org/article", "file_id": "article"},
        "hero_file": {"download_url": "https://attachments.example.org/hero", "file_id": "hero"},
        "review_baseline": original, "idempotency_key": "fixture-rewrite-key-unique",
    }
    inline = {"slug": "fixture", "markdown": "# Revised", "hero_base64": "placeholder",
              "hero_credit": "fixture", "hero_license": "fixture"}

    def call(client, tool, args, access=token, *, raw=False):
        response = client.post("/mcp", headers={
            "Authorization": f"Bearer {access}", "Accept": "application/json, text/event-stream",
        }, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})
        result = response.json()["result"]
        return result if raw else result["structuredContent"]

    def settle(client, job):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status = call(client, "get_delivery", job)["status"]
            if status != "running":
                return status
            time.sleep(0.02)
        pytest.fail("The fixture delivery did not finish.")

    with TestClient(app(), base_url=CONFIG.origin) as client:
        store = JobStore(database)
        for ref, rubric in ((original, RUBRIC_VERSION), (obsolete, "obsolete")):
            assert store.reserve(ref["job_id"], ref["job_token"], owner=principal.owner)[0] == "reserved"
            store.finish(ref["job_id"], {"status": "verified", "revision_sha256": revision,
                                        "review": {**review, "rubric_version": rubric}}, time.time() + 60, b"archive")
        assert call(client, "start_delivery_with_files", attached, other) == {"status": "not_found"}
        assert call(client, "start_delivery_with_files", {**attached, "review_baseline": obsolete})[
            "status"] == "baseline_unavailable"
        assert call(client, "start_delivery", {"request": inline, "review_baseline": original}, other) == {
            "status": "not_found"}
        assert not fetched
        started = call(client, "start_delivery_with_files", attached)
        job = {key: started[key] for key in ("job_id", "job_token")}
        assert settle(client, job) == "blocked" and fetched == ["article", "hero"]
        assert call(client, "delete_delivery", original)["status"] == "deleted"
        replay = call(client, "start_delivery_with_files", attached)
        assert replay["replayed"] and replay["job_id"] == job["job_id"]
        assert call(client, "start_delivery_with_files", {**attached, "review_baseline": obsolete})[
            "status"] == "conflict"
        assert fetched == ["article", "hero"]

    with TestClient(app(), base_url=CONFIG.origin) as client:
        if generated_hero:
            from io import BytesIO
            from zipfile import ZipFile

            from server.delivery_core import sha256

            media = BytesIO()
            image = b"regenerated synthetic hero"
            with ZipFile(media, "w") as archive:
                archive.writestr("hero.jpg", image)
                archive.writestr("media.json", json.dumps({
                    "kind": "hero", "filename": "hero.jpg", "credit": "Generated fixture",
                    "revision_sha256": sha256(inline["markdown"].encode()), "asset_sha256": sha256(image),
                }))
            tool = "repair_delivery_with_media_hero"
            approved_media = {"job_id": "d" * 32, "job_token": "regenerated-media"}
            foreign_media = "e" * 32
            for media_id, owner in ((approved_media["job_id"], principal.owner),
                                    (foreign_media, JWTVerifier(CONFIG).verify(other).owner)):
                assert store.reserve(media_id, approved_media["job_token"], owner=owner, kind="media")[0] == "reserved"
                store.finish(media_id, {"status": "media_ready"}, time.time() + 60, media.getvalue())
            request = {"previous_delivery": job, "markdown": inline["markdown"], "slug": inline["slug"],
                       "media_job_id": approved_media["job_id"], "media_job_token": approved_media["job_token"],
                       "hero_license": "Approved terms", "idempotency_key": "generated-hero-repair-key"}
            read_only = call(client, tool, request, issue_token(), raw=True)
            assert "insufficient_scope" in read_only["_meta"]["mcp/www_authenticate"][0]
            assert call(client, tool, {**request, "media_job_id": foreign_media}, other)["status"] == "not_found"
            assert call(client, tool, {**request, "media_job_id": foreign_media})["status"] == "not_found"
            assert call(client, tool, {**request, "markdown": "# Different"})["status"] == "input_error"
            repaired = call(client, tool, request)
        else:
            repaired = call(client, "repair_delivery", {"request": inline, "previous_job_id": job["job_id"],
                                                         "previous_job_token": job["job_token"]})
        repaired_job = {key: repaired[key] for key in job}
        assert settle(client, repaired_job) == "blocked"
        if generated_hero:
            report = call(client, "get_delivery", repaired_job)
            assert report["draft_id"] == job["job_id"]
            assert report["repair"]["failed_attempts"] == 2
            assert call(client, tool, {**request, "idempotency_key": "stale-parent-hero-repair"})[
                "status"] == "not_repairable"
            next_attempt = call(client, tool, {**request, "previous_delivery": repaired_job,
                                               "idempotency_key": "last-generated-hero-repair"})
            latest = {key: next_attempt[key] for key in job}
            assert settle(client, latest) == "blocked"
            assert call(client, tool, {**request, "previous_delivery": latest,
                                       "idempotency_key": "exhausted-generated-hero-repair"})["status"] == "repair_limit"
            assert call(client, "delete_delivery", approved_media)["status"] == "deleted"
            assert call(client, "delete_delivery", job)["status"] == "deleted"
            assert call(client, tool, request) == {**repaired_job, "status": "blocked", "replayed": True}
            assert call(client, tool, {**request, "previous_delivery": repaired_job})["status"] == "conflict"
    attempts = 3 if generated_hero else 2
    assert baselines == [{"revision_sha256": revision, "rubric_version": RUBRIC_VERSION, "score": 98}] * attempts


def test_repair_tool_preserves_ownership_and_charges_only_completed_checks(tmp_path, issue_token, monkeypatch):
    database = tmp_path / "jobs.sqlite3"
    app = create_app(("fixture",), OPERATOR_TOKEN, 8765, database, oauth_config=CONFIG,
                     attachment_hosts=["attachments.example.org"])
    monkeypatch.setattr("server.mcp_delivery.run_worker", lambda *args, **kwargs: (
        {"status": "blocked", "gates": [{"gate": 4, "passed": False, "violations": ["Fixture finding"]}]}, None,
    ))
    token = issue_token("blog:read blog:write")
    other = issue_token("blog:read blog:write", claims={"sub": "editor-b"})
    identity = JWTVerifier(CONFIG).verify(token)
    previous = {"previous_job_id": "b" * 32, "previous_job_token": "previous-token"}
    payload = {
        **previous,
        "request": {"slug": "fixture", "markdown": "# Revised draft", "hero_base64": "placeholder",
                    "hero_credit": "fixture", "hero_license": "test"},
        "idempotency_key": "fixture-repair-key-unique",
    }

    with TestClient(app, base_url=CONFIG.origin) as client:
        store = JobStore(database)
        assert store.reserve(previous["previous_job_id"], previous["previous_job_token"],
                             owner=identity.owner)[0] == "reserved"
        store.finish(previous["previous_job_id"], {"status": "blocked"}, time.time() + 90, None)

        def tool(name, arguments, access):
            response = client.post("/mcp", headers={
                "Authorization": f"Bearer {access}", "Accept": "application/json, text/event-stream",
            }, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": name, "arguments": arguments}})
            return response.json()["result"]

        reader = tool("repair_delivery", payload, issue_token())
        assert 'error="insufficient_scope"' in reader["_meta"]["mcp/www_authenticate"][0]
        assert tool("repair_delivery", payload, other)["structuredContent"]["status"] == "not_found"
        started = tool("repair_delivery", payload, token)["structuredContent"]
        assert started["status"] == "running"
        replay = tool("repair_delivery", payload, token)["structuredContent"]
        assert replay["job_id"] == started["job_id"] and replay["replayed"]
        args = {key: started[key] for key in ("job_id", "job_token")}
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            report = tool("get_delivery", args, token)["structuredContent"]
            if report["status"] != "running":
                break
            time.sleep(0.02)
        assert report["status"] == "blocked"
        assert report["draft_id"] == previous["previous_job_id"]
        assert report["repair"]["failed_attempts"] == 2

        next_files = {
            "previous_job_id": args["job_id"], "previous_job_token": args["job_token"],
            "slug": "fixture", "hero_credit": "fixture", "hero_license": "test",
            "markdown_file": {"download_url": "https://attachments.example.org/article", "file_id": "article"},
            "hero_file": {"download_url": "https://attachments.example.org/hero", "file_id": "hero"},
            "idempotency_key": "fixture-attachment-repair-key",
        }
        fetched = []

        def fetch(_self, file, _limit):
            fetched.append(file.file_id)
            if file.file_id == "analytics":
                return b"Top pages,Clicks,Impressions\n/guide,2,7\n"
            if file.file_id == "sitemap":
                return b"<urlset><url><loc>https://example.com/guide</loc></url></urlset>"
            if file.file_id == "snapshot":
                return b"<a href='/reference'>Reference</a>"
            if file.file_id == "notebook":
                return (b'{"title":"Research","sources":[{"id":"s","title":"Source","document_id":"doc"}],'
                        b'"findings":[{"id":"f","statement":"Notes","citations":[{"source_id":"s",'
                        b'"excerpt":"Headings give structure."}]}]}')
            if file.file_id == "broken-notebook":
                return b"unstructured notebook data"
            return b"# Second revision" if file.file_id == "article" else b"fixture-image"

        monkeypatch.setattr("server.attachments.Attachments.fetch", fetch)
        assert tool("repair_delivery_with_files", next_files, other)["structuredContent"]["status"] == "not_found"
        third = tool("repair_delivery_with_files", next_files, token)["structuredContent"]
        assert third["status"] == "running"
        refreshed = {**next_files, "hero_file": {**next_files["hero_file"],
                     "download_url": "https://attachments.example.org/hero?refresh=second"}}
        replayed = tool("repair_delivery_with_files", refreshed, token)["structuredContent"]
        assert replayed["replayed"] and replayed["job_id"] == third["job_id"]
        changed = {**next_files, "hero_file": {**next_files["hero_file"], "file_id": "different"}}
        assert tool("repair_delivery_with_files", changed, token)["structuredContent"]["status"] == "conflict"
        assert fetched == ["article", "hero"]
        last = {key: third[key] for key in ("job_id", "job_token")}
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            settled = tool("get_delivery", last, token)["structuredContent"]
            if settled["status"] != "running":
                break
            time.sleep(0.02)
        assert settled["repair"]["failed_attempts"] == 3
        assert not settled["repair"]["available"]

        response = client.post("/mcp", headers={"Accept": "application/json, text/event-stream"}, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {},
        })
        tools = {item["name"]: item for item in response.json()["result"]["tools"]}
        attached = tools["start_delivery_with_files"]
        assert attached["_meta"]["openai/fileParams"] == ["markdown_file", "hero_file"]
        file_fields = attached["inputSchema"]["$defs"]["HostFile"]
        assert set(file_fields["properties"]) == {"download_url", "file_id", "mime_type", "file_name"}
        assert set(file_fields["required"]) == {"download_url", "file_id"}

        profile_tool = tools["learn_blog_voice_from_files"]
        assert profile_tool["_meta"]["openai/fileParams"] == ["sample_files"]
        assert profile_tool["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
        learned = tool("learn_blog_voice_from_files", {"sample_files": [next_files["markdown_file"]]},
                       issue_token())["structuredContent"]
        assert learned["sample"]["files"] == ["Sample 1"]
        assert learned["measurement"] == "upstream-style-learner"
        analytics_tool = tools["inspect_analytics_export_file"]
        assert analytics_tool["_meta"]["openai/fileParams"] == ["export_file"]
        assert analytics_tool["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
        analytics = tool("inspect_analytics_export_file", {
            "origin": "https://example.com",
            "provider": "search-console",
            "file_format": "csv",
            "export_file": {"download_url": "https://attachments.example.org/analytics", "file_id": "analytics"},
        }, issue_token())["structuredContent"]
        assert analytics["included_totals"] == {"clicks": 2, "impressions": 7}
        sitemap_tool = tools["import_blog_sitemap_file"]
        assert sitemap_tool["_meta"]["openai/fileParams"] == ["sitemap_file"]
        assert sitemap_tool["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
        attach = {"origin": "https://example.com", "sitemap_file": {
            "download_url": "https://attachments.example.org/sitemap", "file_id": "sitemap",
        }}
        before = len(fetched)
        assert tool("import_blog_sitemap_file", attach, issue_token(scope="blog:write"))["isError"]
        assert len(fetched) == before
        sitemap = tool("import_blog_sitemap_file", attach, issue_token())["structuredContent"]
        assert sitemap["inventory"]["pages"] == [{"url": "https://example.com/guide", "queries": []}]
        assert fetched[-1] == "sitemap"
        snapshot_tool = tools["inspect_blog_link_snapshot_file"]
        assert snapshot_tool["_meta"]["openai/fileParams"] == ["html_file"]
        assert snapshot_tool["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
        snapshot = {
            "inventory": sitemap["inventory"], "page_url": "/guide",
            "html_file": {"download_url": "https://attachments.example.org/snapshot", "file_id": "snapshot"},
        }
        before = len(fetched)
        assert tool("inspect_blog_link_snapshot_file", snapshot, issue_token(scope="blog:write"))["isError"]
        assert len(fetched) == before
        output = tool("inspect_blog_link_snapshot_file", snapshot, issue_token())["structuredContent"]
        assert output["inventory"]["pages"][0]["internal_links"] == ["https://example.com/reference"]
        assert output["audit"]["orphan_candidates"] is None
        assert fetched[-1] == "snapshot"
        evidence_tool = tools["find_notebook_evidence_file"]
        assert evidence_tool["_meta"]["openai/fileParams"] == ["export_file"]
        assert evidence_tool["_meta"]["securitySchemes"][0]["scopes"] == ["blog:read"]
        evidence_args = {"question": "headings", "export_file": {
            "download_url": "https://attachments.example.org/notebook", "file_id": "notebook",
        }}
        before = len(fetched)
        assert tool("find_notebook_evidence_file", evidence_args, issue_token(scope="blog:write"))["isError"]
        assert len(fetched) == before
        evidence = tool("find_notebook_evidence_file", evidence_args, issue_token())["structuredContent"]
        assert evidence["passages"][0]["source"]["document_id"] == "doc"
        assert fetched[-1] == "notebook"
        broken = {**evidence_args, "export_file": {**evidence_args["export_file"], "file_id": "broken-notebook"}}
        assert tool("find_notebook_evidence_file", broken, issue_token())["structuredContent"]["status"] == "input_error"
