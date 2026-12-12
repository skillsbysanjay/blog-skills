"""Check the MCP request limit through the HTTP entry point."""

import anyio
from starlette.testclient import TestClient

from server.mcp_delivery import create_app


TOKEN = "loopback-fixture-token-0123456789"


def test_mcp_body_limit_preserves_authentication_and_accepts_the_boundary(tmp_path, monkeypatch):
    monkeypatch.setattr("server.mcp_delivery.MAX_MCP_BODY_BYTES", 256)
    app = create_app(("not-invoked",), TOKEN, 8765, tmp_path / "jobs.sqlite3")
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        payload = b'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'.ljust(256)
        assert client.post("/mcp", content=payload + b" ").status_code == 401
        denied = client.post("/mcp", content=payload + b" ", headers=headers)
        assert denied.status_code == 413
        allowed = client.post("/mcp", content=payload, headers=headers)
        assert allowed.status_code == 200
        assert any(tool["name"] == "analyze_draft" for tool in allowed.json()["result"]["tools"])
        assert client.get("/metrics", headers=headers).status_code == 200


def test_mcp_chunk_limit_stops_reading_and_rejects_oversized_length_before_receiving(tmp_path, monkeypatch):
    monkeypatch.setattr("server.mcp_delivery.MAX_MCP_BODY_BYTES", 4)
    app = create_app(("not-invoked",), TOKEN, 8765, tmp_path / "jobs.sqlite3")
    received = []
    sent = []
    scope = request_scope()

    async def receive():
        received.append(None)
        assert len(received) <= 2
        return {"type": "http.request", "body": b"123", "more_body": True}

    async def send(message):
        sent.append(message)

    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.portal.call(app, scope, receive, send)
        assert len(received) == 2 and sent[0]["status"] == 413

        received.clear()
        sent.clear()
        scope["headers"].append((b"content-length", b"9999999999999999999999"))
        client.portal.call(app, scope, receive, send)
        assert not received and sent[0]["status"] == 413


def request_scope():
    return {
        "type": "http", "method": "POST", "path": "/mcp", "http_version": "1.1",
        "headers": [(b"authorization", f"Bearer {TOKEN}".encode()), (b"host", b"127.0.0.1:8765"),
                    (b"content-type", b"application/json"), (b"accept", b"application/json, text/event-stream")],
    }


def test_mcp_upload_deadline_covers_the_whole_body(tmp_path, monkeypatch):
    monkeypatch.setattr("server.mcp_delivery.MCP_UPLOAD_SECONDS", 0.1)
    app = create_app(("not-invoked",), TOKEN, 8765, tmp_path / "jobs.sqlite3")
    remaining = iter([b'{"jsonrpc":"2.0",', b'"method":"tools/list"}'])
    sent = []

    async def receive():
        await anyio.sleep(0.06)
        return {"type": "http.request", "body": next(remaining), "more_body": True}

    async def send(message):
        sent.append(message)

    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.portal.call(app, request_scope(), receive, send)
    assert sent[0]["status"] == 408
