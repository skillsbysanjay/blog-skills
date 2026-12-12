"""Use in-process responses for attachment URL, transport and byte-limit checks."""

import io

import pytest

from server.attachments import Attachments, HostFile
from server.delivery_core import DeliveryError


class Response(io.BytesIO):
    def __init__(self, payload, status=200, headers=None):
        super().__init__(payload)
        self.status = status
        self.headers = headers or {}

    def getheader(self, name, fallback=None):
        return self.headers.get(name, fallback)


def file(url):
    return HostFile(download_url=url, file_id="file_fixture")


def test_allowed_file_get_uses_pinned_address_and_keeps_the_query(monkeypatch):
    files = Attachments(["attachments.example.org"])
    checked = []

    def resolve(url):
        checked.append(url)
        return True, None, "attachments.example.org", 443, [(None, None, None, None, ("public-fixture", 443))]

    class Connection:
        def __init__(self, host, address, port, timeout):
            assert (host, address, port) == ("attachments.example.org", "public-fixture", 443)

        def request(self, method, path, headers):
            assert (method, path) == ("GET", "/object?signature=test")
            assert headers == {"Accept-Encoding": "identity"}

        def getresponse(self):
            return Response(b"# Draft", headers={"Content-Length": "7"})

        def close(self):
            pass

    monkeypatch.setattr("server.attachments.blog_preflight._resolve_public_http_url", resolve)
    monkeypatch.setattr("server.attachments.blog_preflight._PinnedHTTPSConnection", Connection)
    url = "https://attachments.example.org/object?signature=test"
    assert files.fetch(file(url), 20) == b"# Draft"
    assert checked == [url]


@pytest.mark.parametrize("url", [
    "http://attachments.example.org/document",
    "https://unconfigured.example.org/document",
    "https://attachments.example.org:444/document",
    "https://attachments.example.org/document#fragment",
])
def test_unconfigured_downloads_never_resolve(url, monkeypatch):
    monkeypatch.setattr("server.attachments.blog_preflight._resolve_public_http_url",
                        lambda *_: pytest.fail("The origin must be checked before DNS"))
    with pytest.raises(DeliveryError):
        Attachments(["attachments.example.org"]).fetch(file(url), 100)


@pytest.mark.parametrize(("status", "payload", "headers"), [
    (302, b"", {"Location": "https://unconfigured.example.org/document"}),
    (200, b"too many bytes", {}),
    (200, b"123", {"Content-Length": "4"}),
    (200, b"123", {"Content-Encoding": "gzip"}),
])
def test_rejects_redirects_excess_bytes_and_incomplete_responses(monkeypatch, status, payload, headers):
    class Connection:
        def __init__(self, *_args, **_kwargs):
            pass

        def request(self, *_args, **_kwargs):
            pass

        def getresponse(self):
            return Response(payload, status, headers)

        def close(self):
            pass

    monkeypatch.setattr("server.attachments.blog_preflight._resolve_public_http_url",
                        lambda _url: (True, None, "attachments.example.org", 443,
                                      [(None, None, None, None, ("public-fixture", 443))]))
    monkeypatch.setattr("server.attachments.blog_preflight._PinnedHTTPSConnection", Connection)
    with pytest.raises(DeliveryError):
        Attachments(["attachments.example.org"]).fetch(file("https://attachments.example.org/file"), 4)
