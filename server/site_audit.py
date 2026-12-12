"""Analyze a supplied site inventory and comparable Search Console exports."""

from collections import defaultdict
from datetime import date
from typing import Annotated, Any, Literal
from urllib.parse import SplitResult, urljoin, urlsplit, urlunsplit
from xml.etree.ElementTree import Element, ParseError

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
import html5lib
from pydantic import BaseModel, ConfigDict, Field

from scripts.content_decay import analyze_decay, normalize_page
from server.delivery_core import DeliveryError


URL = Annotated[str, Field(min_length=1, max_length=2048)]
Phrase = Annotated[str, Field(min_length=1, max_length=300)]
Count = Annotated[int, Field(ge=0, le=10**12)]
MAX_INVENTORY_PAGES = 1000
MAX_PAGE_LINKS = 250
MAX_SITEMAP_BYTES = 512 * 1024
MAX_SNAPSHOT_BYTES = 256 * 1024
MAX_SNAPSHOT_TOTAL_BYTES = 1024 * 1024
MAX_SNAPSHOTS = 10
SITEMAP_NAMESPACE = "http://www.sitemaps.org/schemas/sitemap/0.9"
HTML_WHITESPACE = " \t\f\r\n"


class SitePage(BaseModel):
    url: URL
    primary_keyword: Phrase | None = None
    search_intent: Phrase | None = None
    queries: list[Phrase] = Field(default_factory=list, max_length=100)
    internal_links: list[URL] | None = Field(default=None, max_length=MAX_PAGE_LINKS)


class Inventory(BaseModel):
    origin: URL
    pages: list[SitePage] = Field(min_length=1, max_length=MAX_INVENTORY_PAGES)
    complete_inventory: bool = False
    entry_urls: list[URL] = Field(default_factory=list, max_length=50)


class PageSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_url: URL
    html: Annotated[str, Field(min_length=1, max_length=MAX_SNAPSHOT_BYTES)]


class SearchRow(BaseModel):
    page: URL
    clicks: Count
    impressions: Count


class SearchExport(BaseModel):
    start: date
    end: date
    scope: Annotated[str, Field(min_length=1, max_length=1000)]
    rows: list[SearchRow] = Field(max_length=5000)


def parse_url(value: str) -> SplitResult:
    if any(char.isspace() or ord(char) < 32 or char == "\\" for char in value):
        raise DeliveryError(f"Invalid URL: {value!r}.")
    try:
        parts = urlsplit(value)
        parts.port  # Validate a port, if present.
    except ValueError as exc:
        raise DeliveryError(f"Invalid URL: {value!r}.") from exc
    if parts.username is not None or parts.password is not None:
        raise DeliveryError("URLs must omit user credentials.")
    return parts


def site_origin(value: str) -> str:
    parts = parse_url(value)
    if parts.scheme != "https" or not parts.hostname or parts.path not in ("", "/") or parts.query or parts.fragment:
        raise DeliveryError("Supply an HTTPS origin, such as https://example.com.")
    return urlunsplit((parts.scheme, parts.netloc.lower(), "/", "", ""))


def inventory_url(origin: str, value: str, source: str | None = None) -> str | None:
    raw = parse_url(value)
    if source is None and not raw.scheme and (raw.netloc or not raw.path.startswith("/")):
        raise DeliveryError("Use absolute HTTPS URLs or root-relative paths for inventory and export pages.")
    parts = parse_url(urljoin(source or origin, value))
    if (parts.scheme, parts.netloc.lower()) != ("https", urlsplit(origin).netloc):
        if source is not None:
            return None
        raise DeliveryError(f"Page is outside the supplied site origin: {value!r}.")
    return normalize_page(parts.geturl())


def sitemap_entries(sitemap_xml: str) -> tuple[str, str, list[Element]]:
    try:
        payload_size = len(sitemap_xml.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise DeliveryError("Supply a UTF-8 XML sitemap.") from exc
    if payload_size > MAX_SITEMAP_BYTES:
        raise DeliveryError("The sitemap exceeds 512 KiB. Select a smaller child sitemap or split the export.")
    try:
        root = fromstring(sitemap_xml, forbid_dtd=True)
    except (ParseError, DefusedXmlException, ValueError) as exc:
        raise DeliveryError("Supply valid sitemap XML without a document type declaration.") from exc

    namespace, separator, kind = root.tag.rpartition("}")
    prefix = namespace + separator
    if prefix not in ("", f"{{{SITEMAP_NAMESPACE}}}") or kind not in ("urlset", "sitemapindex"):
        raise DeliveryError("Supply a sitemap URL set or sitemap index.")
    item_tag = "url" if kind == "urlset" else "sitemap"
    items = root.findall(prefix + item_tag)
    if not items or len(items) > MAX_INVENTORY_PAGES:
        raise DeliveryError(f"Supply a sitemap with 1 to {MAX_INVENTORY_PAGES} entries.")
    return kind, prefix, items


def sitemap_location(item: Element, prefix: str, index: int) -> tuple[str, SplitResult]:
    locations = item.findall(prefix + "loc")
    location = (locations[0].text or "").strip() if len(locations) == 1 and not len(locations[0]) else ""
    try:
        parts = parse_url(location)
        if len(location) > 2048 or parts.scheme not in ("http", "https") or not parts.hostname:
            raise DeliveryError("Invalid sitemap location.")
    except DeliveryError as exc:
        raise DeliveryError(f"Sitemap entry {index} needs one valid absolute HTTP or HTTPS location.") from exc
    return location, parts


def import_sitemap(origin: str, sitemap_xml: str) -> dict[str, Any]:
    origin = site_origin(origin)
    kind, prefix, items = sitemap_entries(sitemap_xml)
    scope = urlsplit(origin).netloc
    included = {}
    out_of_scope = 0
    duplicates = 0
    for index, item in enumerate(items, start=1):
        _, parts = sitemap_location(item, prefix, index)
        if parts.scheme != "https" or parts.netloc.lower() != scope:
            out_of_scope += 1
            continue
        url = urlunsplit(("https", scope, parts.path, parts.query, ""))
        key = normalize_page(url) if kind == "urlset" else url
        if key in included:
            duplicates += 1
        else:
            included[key] = url

    result = {
        "status": "ok" if included else "no_in_scope_entries",
        "kind": kind,
        "entry_count": len(items),
        "duplicate_count": duplicates,
        "out_of_scope_count": out_of_scope,
    }
    if kind == "sitemapindex":
        return {**result, "child_sitemaps": list(included.values())}
    inventory = Inventory(origin=origin, pages=[SitePage(url=url) for url in included.values()]) if included else None
    return {**result, "inventory": inventory.model_dump(exclude_none=True) if inventory else None}


def snapshot_links(origin: str, page_url: str, html: str) -> list[str]:
    """Read static HTML link targets without running scripts or opening resources."""
    document = html5lib.parse(html, namespaceHTMLElements=False, scripting=True)
    first_base = None
    hrefs = []
    pending = [document]
    while pending:
        node = pending.pop()
        if node.tag == "template":
            continue
        href = node.get("href")
        if href is not None:
            if node.tag == "base" and first_base is None:
                first_base = href
            elif node.tag in ("a", "area"):
                hrefs.append(href)
        pending.extend(reversed(node))

    base = page_url
    if first_base is not None:
        try:
            candidate = urljoin(page_url, first_base.strip(HTML_WHITESPACE))
            parts = parse_url(candidate)
            if parts.scheme in ("http", "https") and parts.hostname:
                base = candidate
        except (DeliveryError, ValueError):
            pass

    links = set()
    page_key = normalize_page(page_url)
    for href in hrefs:
        try:
            url = inventory_url(origin, href.strip(HTML_WHITESPACE), base)
        except DeliveryError:
            continue
        if url is not None and url != page_key:
            if len(url) > 2048:
                raise DeliveryError("The snapshot contains an in-scope link longer than 2,048 characters.")
            links.add(url)
            if len(links) > MAX_PAGE_LINKS:
                raise DeliveryError(f"The snapshot exceeds {MAX_PAGE_LINKS} distinct in-scope links.")
    return sorted(links)


def validate_snapshots(snapshots: list[PageSnapshot]) -> None:
    if not 1 <= len(snapshots) <= MAX_SNAPSHOTS:
        raise DeliveryError(f"Supply from 1 to {MAX_SNAPSHOTS} HTML snapshots.")
    try:
        sizes = [len(snapshot.html.encode("utf-8")) for snapshot in snapshots]
    except UnicodeEncodeError as exc:
        raise DeliveryError("Supply UTF-8 HTML snapshots.") from exc
    if max(sizes) > MAX_SNAPSHOT_BYTES or sum(sizes) > MAX_SNAPSHOT_TOTAL_BYTES:
        raise DeliveryError("Supply at most 256 KiB per HTML snapshot and 1 MiB in total.")
    if any(not snapshot.html.strip() for snapshot in snapshots):
        raise DeliveryError("The HTML snapshot is empty.")


def add_snapshot_links(inventory: Inventory, snapshots: list[PageSnapshot]) -> dict[str, Any]:
    origin = site_origin(inventory.origin)
    validate_snapshots(snapshots)

    pages = {}
    for page in inventory.pages:
        key = inventory_url(origin, page.url)
        if key in pages:
            raise DeliveryError(f"Duplicate inventory URL: {key}.")
        pages[key] = page
    observed = {}
    for snapshot in snapshots:
        key = inventory_url(origin, snapshot.page_url)
        if key not in pages or key in observed:
            raise DeliveryError("Each snapshot must correspond to a distinct page in the supplied inventory.")
        page_url = urljoin(origin, snapshot.page_url)
        links = snapshot_links(origin, page_url, snapshot.html)
        pages[key] = pages[key].model_copy(update={"internal_links": links})
        observed[key] = len(links)
    revised = inventory.model_copy(update={"pages": list(pages.values())})
    return {
        "status": "ok",
        "observed_link_counts": observed,
        "inventory": revised.model_dump(exclude_none=True),
        "audit": inspect_inventory(revised),
    }


def inspect_inventory(inventory: Inventory) -> dict[str, Any]:
    origin = site_origin(inventory.origin)
    pages = {}
    raw_urls = {}
    for page in inventory.pages:
        url = inventory_url(origin, page.url)
        if url in pages:
            raise DeliveryError(f"Duplicate inventory URL: {url}.")
        pages[url] = page
        raw_urls[url] = urljoin(origin, page.url)

    entries = {normalize_page(origin), *(inventory_url(origin, url) for url in inventory.entry_urls)}
    missing_links = sorted(url for url, page in pages.items() if page.internal_links is None)
    incoming = dict.fromkeys(pages, 0)
    outside = []
    signals = defaultdict(set)
    for url, page in pages.items():
        if page.primary_keyword:
            keyword = " ".join(page.primary_keyword.casefold().split())
            if keyword:
                signals[("primary_keyword", keyword)].add(url)
        for query in page.queries:
            term = " ".join(query.casefold().split())
            if term:
                signals[("supplied_search_query", term)].add(url)
        targets = {inventory_url(origin, link, raw_urls[url]) for link in page.internal_links or []}
        for target in sorted(targets - {None, url}):
            if target in pages:
                incoming[target] += 1
            else:
                outside.append({"source": url, "target": target})

    complete_links = inventory.complete_inventory and not missing_links
    return {
        "status": "ok",
        "page_count": len(pages),
        "complete_inventory_declared": inventory.complete_inventory,
        "pages_without_link_data": missing_links,
        "incoming_links_from_inventory": dict(sorted(incoming.items())),
        "targets_outside_inventory": outside,
        "orphan_candidates": sorted(url for url, count in incoming.items() if count == 0 and url not in entries)
        if complete_links else None,
        "overlap_candidates": [
            {"signal": kind, "term": term, "pages": [
                {"url": url, "supplied_intent": pages[url].search_intent} for url in sorted(matches)
            ]}
            for (kind, term), matches in sorted(signals.items()) if len(matches) > 1
        ],
    }


def export_pages(origin: str, export: SearchExport) -> dict[str, dict[str, Any]]:
    pages = {}
    for row in export.rows:
        url = inventory_url(origin, row.page)
        if url in pages:
            raise DeliveryError(f"Duplicate export page: {url}. Use page totals with one row per URL.")
        pages[url] = {"page": url, "clicks": row.clicks, "impressions": row.impressions}
    return pages


def compare_exports(origin: str, current: SearchExport, previous: SearchExport,
                    metric: Literal["clicks", "impressions"], threshold: float) -> dict[str, Any]:
    origin = site_origin(origin)
    if not previous.start <= previous.end < current.start <= current.end:
        raise DeliveryError("Supply ordered, non-overlapping current and previous dates.")
    if current.end - current.start != previous.end - previous.start:
        raise DeliveryError("The two inclusive date windows must have equal length.")
    if not current.scope.strip() or current.scope.strip() != previous.scope.strip():
        raise DeliveryError("Both exports must declare the same property, search type, and filters.")

    current_pages = export_pages(origin, current)
    previous_pages = export_pages(origin, previous)
    shared = sorted(current_pages.keys() & previous_pages.keys())
    report = analyze_decay([current_pages[url] for url in shared], [previous_pages[url] for url in shared],
                           metric=metric, threshold=threshold) if shared else None
    return {
        "status": "ok" if shared else "no_comparable_pages",
        "scope": current.scope.strip(),
        "current_period": {"start": current.start.isoformat(), "end": current.end.isoformat()},
        "previous_period": {"start": previous.start.isoformat(), "end": previous.end.isoformat()},
        "current_export_pages": len(current_pages),
        "previous_export_pages": len(previous_pages),
        "shared_page_count": len(shared),
        "only_in_current_export": sorted(current_pages.keys() - previous_pages.keys()),
        "only_in_previous_export": sorted(previous_pages.keys() - current_pages.keys()),
        "shared_pages_report": report,
    }
