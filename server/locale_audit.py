"""Audit locale annotations and coverage against supplied translation inventories."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from html import escape
import re
from typing import Annotated, Any

import html5lib
from pydantic import BaseModel, Field, HttpUrl, StringConstraints, ValidationError, field_validator
import pycountry

from server.delivery_core import DeliveryError, sha256
from server.site_audit import (
    HTML_WHITESPACE, PageSnapshot, parse_url, sitemap_entries, sitemap_location, validate_snapshots,
)
from server.translation_parity import read_locale_frontmatter


Locale = Annotated[str, Field(min_length=2, max_length=10)]
MAX_LOCALE_SITEMAPS = 4
XHTML_LINK = "{http://www.w3.org/1999/xhtml}link"
LOCALE_PATTERN = re.compile(r"([a-z]{2})(?:-([a-z]{4}))?(?:-([a-z]{2}))?", re.IGNORECASE | re.ASCII)


class Alternate(BaseModel):
    locale: Locale
    url: HttpUrl


class Variant(BaseModel):
    locale: Locale
    url: HttpUrl | None = None
    canonical: HttpUrl | None = None
    alternates: list[Alternate] | None = Field(default=None, max_length=101)
    modified: date | None = None
    title: Annotated[str, Field(max_length=300)] | None = None
    description: Annotated[str, Field(max_length=600)] | None = None
    neutral_market: bool = False


class TranslationGroup(BaseModel):
    group_id: Annotated[str, Field(min_length=1, max_length=100)]
    source_locale: Locale
    variants: list[Variant] = Field(min_length=1, max_length=100)
    default_url: HttpUrl | None = None

    @field_validator("group_id")
    @classmethod
    def group_id_is_nonempty(cls, group_id: str) -> str:
        if not group_id.strip():
            raise ValueError("A translation group needs a stable identifier.")
        return group_id.strip()


class CoverageGroup(BaseModel):
    group_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    source_locale: Locale
    versions: dict[Locale, HttpUrl | None] = Field(min_length=1, max_length=100)


class LocaleCoverage(BaseModel):
    expected_locales: list[Locale] = Field(min_length=1, max_length=100)
    groups: list[CoverageGroup] = Field(min_length=1, max_length=100)
    complete_inventory: bool = False


def normalize_locale(code: str, *, allow_default: bool = False) -> str:
    if allow_default and code.casefold() == "x-default":
        return "x-default"
    match = LOCALE_PATTERN.fullmatch(code)
    if not match:
        raise DeliveryError(f"Invalid locale {code!r}. Use a language, optional script and optional region.")
    language, script, region = match.groups()
    language = language.lower()
    if not pycountry.languages.get(alpha_2=language):
        raise DeliveryError(f"Unknown language in locale {code!r}.")
    if script and not pycountry.scripts.get(alpha_4=script.title()):
        raise DeliveryError(f"Unknown script in locale {code!r}.")
    if region and not pycountry.countries.get(alpha_2=region.upper()):
        raise DeliveryError(f"Unknown region in locale {code!r}.")
    return "-".join(part for part in (language, script.title() if script else "", region.upper() if region else "") if part)


def url_text(url: HttpUrl | None) -> str | None:
    if url is None:
        return None
    if url.username is not None or url.password is not None or url.fragment is not None:
        raise DeliveryError("Locale URLs must omit fragments and credentials.")
    return str(url)


def inspect_coverage(inventory: LocaleCoverage) -> dict[str, Any]:
    expected = [normalize_locale(locale) for locale in inventory.expected_locales]
    if len(set(expected)) != len(expected):
        raise DeliveryError("Expected locale tags must be distinct after normalization.")
    if len({group.group_id for group in inventory.groups}) != len(inventory.groups):
        raise DeliveryError("Translation group IDs must be distinct.")

    absence = "missing" if inventory.complete_inventory else "unobserved"
    states = ("url_supplied", "url_pending", absence)
    by_locale = {locale: Counter({state: 0 for state in states}) for locale in expected}
    rows = []
    for group in inventory.groups:
        source = normalize_locale(group.source_locale)
        versions: dict[str, str | None] = {}
        for raw_locale, url in group.versions.items():
            locale = normalize_locale(raw_locale)
            if locale in versions:
                raise DeliveryError(f"Repeated locale {locale!r} in group {group.group_id!r}.")
            versions[locale] = url_text(url)
        if source not in versions:
            raise DeliveryError(f"Include the source locale in group {group.group_id!r}.")
        known_urls = [url for url in versions.values() if url is not None]
        if len(set(known_urls)) != len(known_urls):
            raise DeliveryError(f"Each locale needs a distinct URL in group {group.group_id!r}.")

        cells = {}
        for locale in expected:
            if locale == source:
                continue
            url = versions.get(locale)
            state = absence
            if locale in versions:
                state = "url_supplied" if url is not None else "url_pending"
            cells[locale] = {"status": state, "url": url}
            by_locale[locale][state] += 1
        rows.append({"group_id": group.group_id, "source_locale": source, "translations": cells})

    totals = {state: sum(counts[state] for counts in by_locale.values()) for state in states}
    return {
        "complete_inventory": inventory.complete_inventory,
        "expected_locales": expected,
        "groups": rows,
        "by_locale": {locale: dict(counts) for locale, counts in by_locale.items()},
        "summary": {"expected_translations": sum(totals.values()), **totals},
    }


def _absolute_url(href: str) -> HttpUrl:
    parts = parse_url(href)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise DeliveryError("Use an absolute HTTP or HTTPS URL.")
    url = HttpUrl(href)
    url_text(url)
    return url


@dataclass(frozen=True)
class MarkdownRevision:
    file_digest: str
    body_digest: str
    recorded_source: str | None
    recorded_body: str | None


def _revision_status(recorded: str | None, current: str) -> str:
    if recorded is None:
        return "unrecorded"
    if not re.fullmatch(r"[0-9a-fA-F]{64}", recorded):
        return "invalid_hash"
    return "matches" if recorded.lower() == current else "changed"


def inspect_markdown_coverage(markdowns: list[str], expected_locales: list[str],
                              complete_inventory: bool) -> dict[str, Any]:
    versions: dict[str, dict[str, HttpUrl | None]] = {}
    sources: dict[str, str] = {}
    revisions: dict[str, dict[str, MarkdownRevision]] = {}
    for number, markdown in enumerate(markdowns, start=1):
        try:
            fields, body = read_locale_frontmatter(markdown)
            group = fields.get("translationGroupId") or fields.get("sourceSlug")
            locale_tag = fields.get("lang")
            if not group or not locale_tag:
                raise DeliveryError("Supply lang and a shared translationGroupId or sourceSlug.")
            locale = normalize_locale(locale_tag)
            entries = versions.setdefault(group, {})
            if locale in entries:
                raise DeliveryError("Each group needs at most one draft per locale.")
            for value in (fields.get("sourceLanguage"), fields.get("translatedFrom")):
                if value:
                    source = normalize_locale(value)
                    if sources.setdefault(group, source) != source:
                        raise DeliveryError("Source locale declarations disagree within a group.")
            canonical = fields.get("canonical")
            try:
                entries[locale] = _absolute_url(canonical) if canonical else None
            except (DeliveryError, ValidationError) as exc:
                raise DeliveryError("Use an absolute canonical URL without credentials or fragments.") from exc
            revisions.setdefault(group, {})[locale] = MarkdownRevision(
                sha256(markdown.encode("utf-8")), sha256(body.encode("utf-8")),
                fields.get("sourceHash"), fields.get("translationHash"),
            )
        except DeliveryError as exc:
            raise DeliveryError(f"Markdown file {number}: {exc}") from exc

    groups = []
    for group, entries in versions.items():
        source = sources.get(group)
        if source is None:
            raise DeliveryError(f"Supply sourceLanguage or translatedFrom for group {group!r}.")
        groups.append(CoverageGroup(group_id=group, source_locale=source, versions=entries))
    inventory = LocaleCoverage(groups=groups, expected_locales=expected_locales, complete_inventory=complete_inventory)
    report = inspect_coverage(inventory)
    revision_checks = []
    for group in groups:
        articles = revisions[group.group_id]
        source_digest = articles[group.source_locale].file_digest
        translations = {
            locale: {
                "source_revision": _revision_status(revision.recorded_source, source_digest),
                "translation_body": _revision_status(revision.recorded_body, revision.body_digest),
                "body_sha256": revision.body_digest,
            }
            for locale, revision in articles.items() if locale != group.source_locale
        }
        revision_checks.append({"group_id": group.group_id, "source_file_sha256": source_digest,
                                "translations": translations})
    return {**report, "inventory": inventory.model_dump(mode="json"), "revision_checks": revision_checks}


def match_snapshot_pages(group: TranslationGroup, page_urls: list[str]) -> list[str]:
    known = {url_text(variant.url) for variant in group.variants}
    try:
        pages = [str(_absolute_url(url)) for url in page_urls]
    except (DeliveryError, ValidationError) as exc:
        raise DeliveryError("Use an absolute HTTP or HTTPS URL for each locale snapshot.") from exc
    if len(set(pages)) != len(pages) or not set(pages) <= known:
        raise DeliveryError("Each snapshot must match a distinct locale page in the supplied group.")
    return pages


def inspect_locale_sitemaps(group: TranslationGroup, documents: list[str]) -> dict[str, Any]:
    if not 1 <= len(documents) <= MAX_LOCALE_SITEMAPS:
        raise DeliveryError(f"Supply from 1 to {MAX_LOCALE_SITEMAPS} XML sitemaps.")
    locales_by_url = {url_text(variant.url): normalize_locale(variant.locale)
                      for variant in group.variants if variant.url is not None}
    observed: dict[str, list[Alternate]] = {}
    findings: list[dict[str, Any]] = []
    for document in documents:
        kind, prefix, items = sitemap_entries(document)
        if kind != "urlset":
            raise DeliveryError("Supply sitemap URL sets for the locale pages.")
        for index, item in enumerate(items, start=1):
            location, _ = sitemap_location(item, prefix, index)
            try:
                url = str(_absolute_url(location))
            except (DeliveryError, ValidationError) as exc:
                raise DeliveryError(f"Sitemap entry {index} needs an absolute URL without a fragment.") from exc
            locale = locales_by_url.get(url)
            if locale is None:
                continue
            if url in observed:
                raise DeliveryError(f"Supply one sitemap entry for locale {locale!r}.")
            alternates = []
            for link in item.findall(XHTML_LINK):
                if "alternate" not in link.get("rel", "").lower().split():
                    continue
                try:
                    tag = normalize_locale(link.get("hreflang", "").strip(), allow_default=True)
                    href = _absolute_url(link.get("href", "").strip())
                    alternates.append(Alternate(locale=tag, url=href))
                except (DeliveryError, ValidationError):
                    findings.append({"locale": locale, "issue": "invalid_sitemap_alternate"})
            if len(alternates) > 101:
                raise DeliveryError(f"Supply at most 101 valid alternates for locale {locale!r}.")
            observed[url] = alternates

    revised = group.model_copy(update={"variants": [
        variant.model_copy(update={"alternates": observed.get(url_text(variant.url))}) for variant in group.variants
    ]})
    report = inspect_group(revised)
    return {**report, "findings": [*findings, *report["findings"]],
            "sitemap_pages": {locales_by_url[url]: url for url in observed}}


def _snapshot_variant(variant: Variant, locale: str, html: str,
                      findings: list[dict[str, Any]]) -> Variant:
    document = html5lib.parse(html, namespaceHTMLElements=False, scripting=True)
    canonicals: list[HttpUrl | None] = []
    alternates: list[Alternate] = []
    for link in document.findall("./head/link"):
        rel = link.get("rel", "").lower().split()
        hreflang = link.get("hreflang")
        href = link.get("href", "").strip(HTML_WHITESPACE)
        if "canonical" in rel:
            try:
                canonicals.append(_absolute_url(href))
            except (DeliveryError, ValidationError):
                canonicals.append(None)
                findings.append({"locale": locale, "issue": "invalid_snapshot_canonical"})
        if "alternate" in rel and hreflang is not None:
            try:
                tag = normalize_locale(hreflang.strip(HTML_WHITESPACE), allow_default=True)
                alternates.append(Alternate(locale=tag, url=_absolute_url(href)))
            except (DeliveryError, ValidationError):
                findings.append({"locale": locale, "issue": "invalid_snapshot_alternate"})
    if len(canonicals) > 1:
        findings.append({"locale": locale, "issue": "repeated_snapshot_canonical",
                         "count": len(canonicals)})
    if len(alternates) > 101:
        raise DeliveryError("Supply at most 101 valid alternate links per locale snapshot.")
    canonical = canonicals[0] if len(canonicals) == 1 else None
    return variant.model_copy(update={"canonical": canonical, "alternates": alternates})


def inspect_group(group: TranslationGroup, snapshots: list[PageSnapshot] | None = None) -> dict[str, Any]:
    source = normalize_locale(group.source_locale)
    variants: dict[str, Variant] = {}
    targets: dict[str, str] = {}
    findings: list[dict[str, Any]] = []
    for variant in group.variants:
        locale = normalize_locale(variant.locale)
        if locale in variants:
            raise DeliveryError(f"Repeated locale {locale!r} in the translation group.")
        variants[locale] = variant
        if locale in {"es", "pt", "zh"} and not variant.neutral_market:
            findings.append({"locale": locale, "issue": "market_unspecified"})
        url = url_text(variant.url)
        if url:
            if url in targets.values():
                raise DeliveryError(f"Locale URL {url!r} is assigned to multiple languages.")
            targets[locale] = url
        else:
            findings.append({"locale": locale, "issue": "url_pending"})
    if source not in variants:
        raise DeliveryError("Include the source locale in the translation group.")
    observed_pages: dict[str, str] = {}
    if snapshots is not None:
        validate_snapshots(snapshots)
        pages = match_snapshot_pages(group, [snapshot.page_url for snapshot in snapshots])
        locales_by_url = {url: locale for locale, url in targets.items()}
        for page_url, snapshot in zip(pages, snapshots, strict=True):
            locale = locales_by_url[page_url]
            observed_pages[locale] = page_url
            variants[locale] = _snapshot_variant(variants[locale], locale, snapshot.html, findings)
    default_url = url_text(group.default_url)
    if default_url:
        targets["x-default"] = default_url

    source_modified = variants[source].modified
    for locale, variant in variants.items():
        expected_url = targets.get(locale)
        canonical = url_text(variant.canonical)
        if expected_url and canonical != expected_url:
            missing = "canonical_unobserved_in_snapshot" if locale in observed_pages else "canonical_unverified"
            findings.append({"locale": locale, "issue": "canonical_mismatch" if canonical else missing,
                             "expected": expected_url, "observed": canonical})
        if locale != source and source_modified and variant.modified and variant.modified < source_modified:
            findings.append({"locale": locale, "issue": "older_than_source",
                             "source_modified": source_modified.isoformat(), "modified": variant.modified.isoformat()})
        for field, value in (("title", variant.title), ("description", variant.description)):
            if value is not None and not value.strip():
                findings.append({"locale": locale, "issue": "empty_metadata", "field": field})
        if variant.alternates is None:
            findings.append({"locale": locale, "issue": "alternates_unverified"})
            continue
        observed: dict[str, str] = {}
        for alternate in variant.alternates:
            try:
                tag = normalize_locale(alternate.locale, allow_default=True)
                url = url_text(alternate.url)
            except DeliveryError as exc:
                findings.append({"locale": locale, "issue": "invalid_alternate", "alternate": alternate.locale,
                                 "detail": str(exc)})
                continue
            if tag in observed:
                findings.append({"locale": locale, "issue": "repeated_alternate", "alternate": tag})
            observed[tag] = url
        for tag, expected in targets.items():
            if observed.get(tag) != expected:
                findings.append({"locale": locale, "issue": "alternate_mismatch" if tag in observed else "missing_alternate",
                                 "alternate": tag, "expected": expected, "observed": observed.get(tag)})
        for tag in sorted(observed.keys() - targets.keys()):
            findings.append({"locale": locale, "issue": "alternate_outside_map", "alternate": tag, "observed": observed[tag]})

    # A missing locale URL is represented in the map, while proposed head tags
    # use only destinations the caller supplied.
    head = [f'<link rel="alternate" hreflang="{tag}" href="{escape(url, quote=True)}">' for tag, url in sorted(targets.items())]
    return {
        "group_id": group.group_id,
        "source_locale": source,
        "versions": {locale: targets.get(locale) for locale in sorted(variants)},
        "default_url": default_url,
        "findings": findings,
        "proposed_alternate_html": "\n".join(head),
        **({"snapshot_pages": observed_pages} if snapshots is not None else {}),
    }
