"""Read host-supplied attachments from explicitly configured HTTPS origins."""

from __future__ import annotations

import base64
from http.client import HTTPException
import re
import time
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from scripts import blog_preflight
from server.delivery_core import DeliveryInput, MAX_HERO, MAX_MARKDOWN, DeliveryError


class HostFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    download_url: Annotated[str, Field(min_length=1, max_length=8192)]
    file_id: Annotated[str, Field(min_length=1, max_length=256)]
    mime_type: Annotated[str, Field(max_length=255)] = ""
    file_name: Annotated[str, Field(max_length=255)] = ""


class Attachments:
    def __init__(self, hosts: list[str]):
        self.hosts = {host.lower() for host in hosts}
        for host in self.hosts:
            labels = host.split(".")
            if (
                "." not in host or len(host) > 253 or not labels[-1].isalpha()
                or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)
            ):
                raise ValueError("Attachment hosts must be exact DNS names without ports or wildcards.")

    def fetch(self, file: HostFile, maximum: int) -> bytes:
        url = file.download_url
        try:
            if not url.isascii() or any(ord(char) <= 32 or ord(char) == 127 or char == chr(92) for char in url):
                raise DeliveryError("The attachment URL is not allowed.")
            parts = urlsplit(url)
            if (
                parts.scheme != "https" or parts.hostname not in self.hosts
                or parts.username is not None or parts.password is not None
                or parts.port not in (None, 443) or parts.fragment
                or not parts.path or not parts.path.startswith("/")
            ):
                raise DeliveryError("The attachment URL is not on a configured HTTPS host.")
            ok, _, host, port, addresses = blog_preflight._resolve_public_http_url(url)
            if not ok or not host or port != 443 or not addresses:
                raise DeliveryError("The attachment does not resolve to a public HTTPS address.")

            authority = blog_preflight._PinnedHTTPSConnection(host, addresses[0][4][0], port, timeout=8)
            deadline = time.monotonic() + 15
            try:
                path = parts.path + (("?" + parts.query) if parts.query else "")
                authority.request("GET", path, headers={"Accept-Encoding": "identity"})
                with authority.getresponse() as response:
                    if response.status != 200:
                        raise DeliveryError("The attachment could not be downloaded. Attach it again and retry.")
                    if response.getheader("Content-Encoding", "identity").lower() != "identity":
                        raise DeliveryError("Compressed attachment responses are not supported.")
                    length = response.getheader("Content-Length")
                    if length is not None and (not length.isdecimal() or int(length) > maximum):
                        raise DeliveryError("The attachment is too large.")
                    chunks = bytearray()
                    while len(chunks) <= maximum:
                        if time.monotonic() >= deadline:
                            raise DeliveryError("The attachment download timed out.")
                        piece = response.read1(min(65_536, maximum + 1 - len(chunks)))
                        if not piece:
                            break
                        chunks.extend(piece)
                    if not chunks or len(chunks) > maximum or (length is not None and len(chunks) != int(length)):
                        raise DeliveryError("The attachment is empty, incomplete, or too large.")
                    return bytes(chunks)
            finally:
                authority.close()
        except DeliveryError:
            raise
        except (OSError, HTTPException, ValueError) as exc:
            # Download URLs can contain host-issued credentials.
            raise DeliveryError("The attachment could not be downloaded. Attach it again and retry.") from exc

    def delivery_input(
        self, markdown_file: HostFile, hero_file: HostFile, slug: str, hero_credit: str, hero_license: str,
    ) -> DeliveryInput:
        source = self.fetch(markdown_file, MAX_MARKDOWN)
        try:
            markdown = source.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DeliveryError("Upload the article as UTF-8 Markdown.") from exc
        # The trusted renderer verifies image format, dimensions and byte limits.
        hero = base64.b64encode(self.fetch(hero_file, MAX_HERO)).decode("ascii")
        return DeliveryInput(slug=slug, markdown=markdown, hero_base64=hero,
                             hero_credit=hero_credit, hero_license=hero_license)
