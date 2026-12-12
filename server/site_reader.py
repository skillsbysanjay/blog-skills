"""Read explicitly approved HTTPS site pages for editorial link audits."""

from http.client import HTTPException
from math import isfinite
import re
import socket
from threading import Lock, Timer
from time import monotonic, sleep
from typing import Any
from urllib.parse import urlsplit

from protego import Protego

from scripts import blog_preflight
from server.delivery_core import DeliveryError
from server.site_audit import (
    MAX_SNAPSHOT_BYTES, Inventory, inspect_inventory, inventory_url, parse_url, site_origin, snapshot_links,
)


MAX_APPROVED_PAGES = 4
ROBOTS_BYTES = 512 * 1024
BATCH_SECONDS = 20
AGENT = "ChatGPTBlogAudit"
HOSTNAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")


def _read(
    host: str, address: str, url: str, maximum: int, content_type: str, deadline: float,
) -> tuple[int, str | None]:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise DeliveryError("The page inspection reached its time limit.")
    parts = urlsplit(url)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    connection = blog_preflight._PinnedHTTPSConnection(host, address, 443, timeout=min(remaining, 4.0))
    timer = None
    try:
        connection.connect()
        transport = connection.sock

        def stop_response():
            try:
                transport.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        timer = Timer(max(0, deadline - monotonic()), stop_response)
        timer.daemon = True
        timer.start()
        connection.request("GET", target, headers={
            "User-Agent": AGENT, "Accept": content_type, "Accept-Encoding": "identity",
        })
        with connection.getresponse() as response:
            if response.status != 200:
                return response.status, None
            mime = response.headers.get_content_type()
            charset = response.headers.get_content_charset()
            if mime != content_type or (charset is not None and charset not in ("utf-8", "utf8", "us-ascii")):
                raise DeliveryError("The response is not the expected UTF-8 document type.")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise DeliveryError("The origin returned a compressed response.")
            length = response.getheader("Content-Length")
            if length is not None and (not length.isdecimal() or len(length) > 12 or int(length) > maximum):
                raise DeliveryError("The response exceeds the size limit or has an invalid length.")
            body = bytearray()
            while len(body) <= maximum:
                if monotonic() >= deadline:
                    raise DeliveryError("The page inspection reached its time limit.")
                piece = response.read1(min(65_536, maximum + 1 - len(body)))
                if not piece:
                    break
                body.extend(piece)
            if monotonic() >= deadline:
                raise DeliveryError("The page inspection reached its time limit.")
            if len(body) > maximum or (length is not None and len(body) != int(length)):
                raise DeliveryError("The response was incomplete or exceeded the size limit.")
            return response.status, body.decode("utf-8-sig")
    except (OSError, HTTPException, UnicodeError) as exc:
        raise DeliveryError("The origin did not provide a readable UTF-8 response.") from exc
    finally:
        if timer is not None:
            timer.cancel()
        connection.close()


class ApprovedSiteReader:
    def __init__(self, hosts: list[str]):
        self.hosts = {host.lower() for host in hosts}
        if any(len(host) > 253 or not HOSTNAME.fullmatch(host) for host in self.hosts):
            raise ValueError("Audit hosts must be exact DNS hostnames without ports or wildcards.")
        self.lock = Lock()
        self.last_request: dict[str, float] = {}
        self.host_delay: dict[str, float] = {}

    def _request(self, host, address, url, maximum, mime, deadline, delay=1.0):
        pause = self.last_request.get(host, 0) + delay - monotonic()
        if pause > 0:
            if monotonic() + pause >= deadline:
                raise DeliveryError("The origin's crawl delay exceeds the remaining inspection time.")
            sleep(pause)
        try:
            return _read(host, address, url, maximum, mime, deadline)
        finally:
            self.last_request[host] = monotonic()

    def inspect(self, inventory: Inventory, approved_urls: list[str]) -> dict[str, Any]:
        origin = site_origin(inventory.origin)
        host = urlsplit(origin).netloc
        if host not in self.hosts:
            raise DeliveryError("The site origin is outside the operator's audit host list.")
        if not 1 <= len(approved_urls) <= MAX_APPROVED_PAGES:
            raise DeliveryError(f"Approve from 1 to {MAX_APPROVED_PAGES} inventory URLs.")

        audit = inspect_inventory(inventory)
        pages = {inventory_url(origin, page.url): page for page in inventory.pages}
        requested = {}
        for url in approved_urls:
            parts = parse_url(url)
            if (len(url) > 2048 or not url.isascii() or parts.scheme != "https"
                    or parts.netloc.lower() != host or "#" in url):
                raise DeliveryError("Approve exact absolute HTTPS URLs on the inventory origin without fragments.")
            key = inventory_url(origin, url)
            if key not in pages or key in requested:
                raise DeliveryError("Each approved URL must identify a distinct inventory page.")
            requested[key] = url

        if not self.lock.acquire(blocking=False):
            return {"status": "busy", "message": "Another outbound site inspection is in progress."}
        try:
            return self._inspect(host, origin, inventory, pages, requested, audit)
        finally:
            self.lock.release()

    def _inspect(self, host, origin, inventory, pages, requested, previous_audit):
        deadline = monotonic() + BATCH_SECONDS
        ok, _, dns_host, port, addresses = blog_preflight._resolve_public_http_url(origin)
        if not ok or dns_host != host or port != 443 or not addresses:
            raise DeliveryError("The audit host does not resolve exclusively to public HTTPS addresses.")
        address = addresses[0][4][0]
        status, text = self._request(host, address, origin + "robots.txt", ROBOTS_BYTES, "text/plain", deadline,
                                     self.host_delay.get(host, 1.0))
        if status not in (200, 404, 410):
            return {"status": "robots_unavailable", "http_status": status, "audit": previous_audit}
        rules = Protego.parse(text or "")
        delay = rules.crawl_delay(AGENT) or 0
        if not isfinite(delay) or rules.visit_time(AGENT) or rules.request_rate(AGENT):
            return {"status": "robots_schedule", "audit": previous_audit}
        delay = max(1.0, delay)
        self.host_delay[host] = delay

        observations = []
        for key, url in requested.items():
            result = {"url": url}
            observations.append(result)
            if not rules.can_fetch(url, AGENT):
                result["status"] = "robots_disallowed"
                continue
            try:
                code, html = self._request(host, address, url, MAX_SNAPSHOT_BYTES, "text/html", deadline, delay)
                if code != 200:
                    result.update(status="redirect" if 300 <= code < 400 else "http_error", http_status=code)
                    continue
                if not html or not html.strip():
                    raise DeliveryError("The response contained no page markup.")
                links = snapshot_links(origin, url, html)
            except DeliveryError as exc:
                result.update(status="unavailable", reason=str(exc))
                continue
            pages[key] = pages[key].model_copy(update={"internal_links": links})
            result.update(status="observed", link_count=len(links))
        revised = inventory.model_copy(update={"pages": list(pages.values())})
        return {"status": "ok", "observations": observations, "inventory": revised.model_dump(exclude_none=True),
                "audit": inspect_inventory(revised)}
