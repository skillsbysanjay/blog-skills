from email.message import Message
from io import BytesIO
from types import SimpleNamespace

import pytest

from server import site_reader
from server.delivery_core import DeliveryError
from server.site_audit import Inventory


HOST = "blog.example.org"
ORIGIN = f"https://{HOST}"
URLs = [f"{ORIGIN}/guide/", f"{ORIGIN}/old", f"{ORIGIN}/private/preview", f"{ORIGIN}/reference"]


@pytest.fixture
def inventory():
    return Inventory(origin=ORIGIN, complete_inventory=True, pages=[{"url": url} for url in URLs])


@pytest.fixture
def reader(monkeypatch):
    monkeypatch.setattr(site_reader.blog_preflight, "_resolve_public_http_url",
                        lambda _: (True, None, HOST, 443, [(0, 0, 0, "", ("203.0.113.55", 443))]))
    monkeypatch.setattr(site_reader, "sleep", lambda _: None)
    return site_reader.ApprovedSiteReader([HOST])


def test_reads_only_approved_pages_and_keeps_failures_unobserved(reader, inventory, monkeypatch):
    seen = []

    def request(host, address, url, maximum, mime, deadline, delay=1.0):
        seen.append((url, delay))
        if url.endswith("/robots.txt"):
            return 200, "User-agent: *\nDisallow: /private/*\nCrawl-delay: 2"
        if url.endswith("/guide/"):
            return 200, "<a href='/reference'>Guide</a><a href='/not-approved'>Other</a>"
        return 302, None

    monkeypatch.setattr(reader, "_request", request)
    result = reader.inspect(inventory, URLs[:3])
    assert seen == [(f"{ORIGIN}/robots.txt", 1.0), (URLs[0], 2.0), (URLs[1], 2.0)]
    assert reader.host_delay[HOST] == 2.0
    assert [row["status"] for row in result["observations"]] == ["observed", "redirect", "robots_disallowed"]
    assert result["audit"]["incoming_links_from_inventory"][URLs[-1]] == 1
    assert result["audit"]["orphan_candidates"] is None
    assert "internal_links" not in result["inventory"]["pages"][1]
    reader.inspect(inventory, URLs[:1])
    assert seen[-2:] == [(f"{ORIGIN}/robots.txt", 2.0), (URLs[0], 2.0)]
    with reader.lock:
        assert reader.inspect(inventory, URLs[:1])["status"] == "busy"


@pytest.mark.parametrize("bad", [
    "https://elsewhere.test/guide", "https://blog.example.org:443/guide", "/guide/",
    "https://blog.example.org/unapproved", "https://blog.example.org/guide/#part",
])
def test_invalid_approval_never_contacts_origin(reader, inventory, monkeypatch, bad):
    monkeypatch.setattr(reader, "_request", lambda *_: pytest.fail("Unexpected request"))
    with pytest.raises(DeliveryError):
        reader.inspect(inventory, [URLs[0], bad])


def test_non_public_dns_and_unconfigured_origin_are_refused(reader, inventory, monkeypatch):
    monkeypatch.setattr(reader, "_request", lambda *_: pytest.fail("Unexpected request"))
    with pytest.raises(DeliveryError, match="audit host list"):
        site_reader.ApprovedSiteReader(["another.example.org"]).inspect(inventory, URLs[:1])
    monkeypatch.setattr(site_reader.blog_preflight, "_resolve_public_http_url",
                        lambda _: (False, "non-public", None, None, []))
    with pytest.raises(DeliveryError, match="public HTTPS"):
        reader.inspect(inventory, URLs[:1])


@pytest.mark.parametrize(("robots", "expected"), [
    ((403, None), "robots_unavailable"),
    ((503, None), "robots_unavailable"),
    ((302, None), "robots_unavailable"),
    ((200, "User-agent: *\nRequest-rate: 1/5"), "robots_schedule"),
])
def test_ambiguous_robots_policy_stops_page_reads(reader, inventory, monkeypatch, robots, expected):
    def request(host, address, url, *_):
        assert url == f"{ORIGIN}/robots.txt"
        return robots

    monkeypatch.setattr(reader, "_request", request)
    assert reader.inspect(inventory, URLs[:1])["status"] == expected


def test_pinned_transport_sends_one_get_and_enforces_byte_limit(monkeypatch):
    headers = Message()
    headers["Content-Type"] = "text/html; charset=utf-8"
    body = BytesIO(b"<p>Example</p>")

    class Response:
        status = 200

        def __init__(self):
            self.headers = headers

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def getheader(self, name, default=None):
            return headers.get(name, default)

        def read1(self, maximum):
            return body.read(maximum)

    seen = []

    class Connection:
        def __init__(self, host, address, port, timeout):
            seen.append((host, address, port))
            self.sock = SimpleNamespace(shutdown=lambda _: None)

        def connect(self):
            pass

        def request(self, method, path, headers):
            seen.append((method, path, headers))

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(site_reader.blog_preflight, "_PinnedHTTPSConnection", Connection)
    deadline = site_reader.monotonic() + 5
    assert site_reader._read(HOST, "203.0.113.55", ORIGIN + "/guide?lang=en", 32, "text/html", deadline) == (
        200, "<p>Example</p>",
    )
    assert seen == [(HOST, "203.0.113.55", 443), ("GET", "/guide?lang=en", {
        "User-Agent": "ChatGPTBlogAudit", "Accept": "text/html", "Accept-Encoding": "identity",
    })]
    body.seek(0)
    with pytest.raises(DeliveryError, match="size limit"):
        site_reader._read(HOST, "203.0.113.55", ORIGIN, 4, "text/html", deadline)
