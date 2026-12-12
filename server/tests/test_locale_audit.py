from hashlib import sha256

import pytest

from server.delivery_core import DeliveryError
from server.locale_audit import (
    LocaleCoverage, TranslationGroup, inspect_coverage, inspect_group, inspect_locale_sitemaps,
    inspect_markdown_coverage, normalize_locale,
)
from server.site_audit import PageSnapshot


def test_locale_normalizes_iso_codes_and_recognizes_only_explicit_default():
    assert normalize_locale("ZH-hans-us") == "zh-Hans-US"
    assert normalize_locale("PT-br") == "pt-BR"
    assert normalize_locale("x-default", allow_default=True) == "x-default"
    for invalid in ("pt-UK", "es-419", "jp", "zh-Zzzz-QZ", "x-default", "en_US"):
        with pytest.raises(DeliveryError):
            normalize_locale(invalid)


def test_audit_checks_reciprocity_and_distinguishes_pending_urls():
    en = "https://example.com/en/example"
    de = "https://example.de/de/beispiel?a=1&b=2"
    group = TranslationGroup.model_validate({
        "group_id": "example",
        "source_locale": "en",
        "default_url": en,
        "variants": [
            {"locale": "EN", "url": en, "canonical": en, "modified": "2025-03-01", "alternates": [
                {"locale": "en", "url": en}, {"locale": "de", "url": de}, {"locale": "x-default", "url": en}
            ]},
            {"locale": "de", "url": de, "canonical": en, "description": "", "modified": "2025-02-01",
             "alternates": [{"locale": "de", "url": de}, {"locale": "es-QZ", "url": en}]},
            {"locale": "es-MX"},
        ],
    })
    result = inspect_group(group)
    assert result["versions"] == {"en": en, "de": de, "es-MX": None}
    assert result["default_url"] == en
    assert "a=1&amp;b=2" in result["proposed_alternate_html"]
    assert 'hreflang="es-MX"' not in result["proposed_alternate_html"]
    assert not [finding for finding in result["findings"] if finding["locale"] == "en"]
    german = [finding for finding in result["findings"] if finding["locale"] == "de"]
    assert {finding["issue"] for finding in german} == {
        "canonical_mismatch", "older_than_source", "empty_metadata", "invalid_alternate", "missing_alternate"
    }
    assert {finding["alternate"] for finding in german if finding["issue"] == "missing_alternate"} == {"en", "x-default"}


def test_group_needs_one_variant_per_normalized_locale_and_source_presence():
    bad = TranslationGroup.model_validate({
        "group_id": "example", "source_locale": "en", "variants": [{"locale": "de"}],
    })
    with pytest.raises(DeliveryError, match="source locale"):
        inspect_group(bad)
    with pytest.raises(DeliveryError, match="Repeated locale"):
        inspect_group(bad.model_copy(update={"variants": bad.variants * 2}))


def test_snapshots_check_rendered_head_links_and_replace_stale_observations():
    en = "https://example.com/en/guide"
    de = "https://example.de/ratgeber"
    group = TranslationGroup.model_validate({
        "group_id": "guide", "source_locale": "en",
        "variants": [
            {"locale": "en", "url": en, "canonical": de, "alternates": []},
            {"locale": "de", "url": de, "canonical": de},
            {"locale": "fr", "url": "https://example.com/fr/guide"},
        ],
    })
    snapshots = [
        PageSnapshot(page_url=en, html=f"""
            <head>
              <LINK REL="CANONICAL" HREF="{en}">
              <link rel="alternate" hreflang="en" href="{en}">
              <link rel="alternate" hreflang="DE" href="{de}">
              <link rel="alternate" type="application/rss+xml" href="/feed">
            </head>
            <body><link rel="alternate" hreflang="fr" href="https://example.com/fr/guide"></body>
        """),
        PageSnapshot(page_url=de, html=f"""
            <head>
              <link rel="canonical" href="/ratgeber">
              <link rel="canonical" href="{de}">
              <link rel="alternate" hreflang="de" href="{de}">
              <link rel="alternate" hreflang="en" href="//example.com/en/guide">
            </head>
        """),
    ]
    result = inspect_group(group, snapshots)
    assert result["snapshot_pages"] == {"en": en, "de": de}
    assert group.variants[0].alternates == []
    assert [issue["alternate"] for issue in result["findings"] if issue["locale"] == "en"] == ["fr"]
    german = [issue for issue in result["findings"] if issue["locale"] == "de"]
    assert {issue["issue"] for issue in german} == {
        "invalid_snapshot_canonical", "repeated_snapshot_canonical", "canonical_unobserved_in_snapshot",
        "invalid_snapshot_alternate", "missing_alternate",
    }
    assert {issue["alternate"] for issue in german if issue["issue"] == "missing_alternate"} == {"en", "fr"}
    assert {issue["issue"] for issue in result["findings"] if issue["locale"] == "fr"} == {
        "canonical_unverified", "alternates_unverified",
    }


def test_locale_snapshots_require_distinct_known_urls_and_enforce_utf8_bytes():
    page = "https://example.com/en/guide"
    group = TranslationGroup.model_validate({
        "group_id": "guide", "source_locale": "en", "variants": [{"locale": "en", "url": page}],
    })
    snapshot = PageSnapshot(page_url=page, html="<head></head>")
    for invalid in ([snapshot, snapshot], [PageSnapshot(page_url=page + "/", html=snapshot.html)]):
        with pytest.raises(DeliveryError, match="distinct locale page"):
            inspect_group(group, invalid)
    oversized = PageSnapshot(page_url=page, html="é" * (128 * 1024 + 1))
    with pytest.raises(DeliveryError, match="256 KiB"):
        inspect_group(group, [oversized])


def test_inventory_counts_absences_pending_urls_and_mixed_source_locales():
    inventory = LocaleCoverage.model_validate({
        "expected_locales": ["EN", "fr-ca", "de"],
        "groups": [
            {"group_id": "timing", "source_locale": "en",
             "versions": {"EN": "https://example.com/en/timing", "FR-ca": None,
                          "de": "https://example.com/de/laufzeit"}},
            {"group_id": "navigation", "source_locale": "fr-CA",
             "versions": {"fr-ca": "https://example.com/fr/navigation"}},
        ],
    })
    partial = inspect_coverage(inventory)
    assert partial["summary"] == {"expected_translations": 4, "url_supplied": 1, "url_pending": 1, "unobserved": 2}
    assert partial["groups"][0]["translations"] == {
        "fr-CA": {"status": "url_pending", "url": None},
        "de": {"status": "url_supplied", "url": "https://example.com/de/laufzeit"},
    }
    assert partial["by_locale"]["de"] == {"url_supplied": 1, "url_pending": 0, "unobserved": 1}
    complete = inspect_coverage(inventory.model_copy(update={"complete_inventory": True}))
    assert complete["summary"] == {"expected_translations": 4, "url_supplied": 1, "url_pending": 1, "missing": 2}
    assert complete["groups"][1]["translations"]["en"] == {"status": "missing", "url": None}
    assert "fr-CA" not in complete["groups"][1]["translations"]


def test_inventory_rejects_ambiguous_group_and_locale_keys():
    inventory = LocaleCoverage.model_validate({
        "expected_locales": ["fr-CA"],
        "groups": [{"group_id": "intro", "source_locale": "en", "versions": {"en": None}}],
    })
    row, = inventory.groups
    with pytest.raises(DeliveryError, match="Expected locale tags"):
        inspect_coverage(inventory.model_copy(update={"expected_locales": ["fr-ca", "fr-CA"]}))
    with pytest.raises(DeliveryError, match="group IDs"):
        inspect_coverage(inventory.model_copy(update={"groups": [row, row]}))
    with pytest.raises(DeliveryError, match="Repeated locale"):
        ambiguous = row.model_copy(update={"versions": {"en": None, "EN": None}})
        inspect_coverage(inventory.model_copy(update={"groups": [ambiguous]}))
    with pytest.raises(DeliveryError, match="source locale"):
        absent_source = row.model_copy(update={"versions": {"fr": None}})
        inspect_coverage(inventory.model_copy(update={"groups": [absent_source]}))


def test_markdown_inventory_imports_legacy_source_slug_and_reports_conflicts():
    original = "---\nlang: en\nsourceSlug: guide\ncanonical: https://example.com/guide\n---\n# Guide\n"
    translated = "---\nlang: de\nsourceSlug: guide\ntranslatedFrom: EN\n---\n# Anleitung\n"
    report = inspect_markdown_coverage([translated, original], ["de", "fr"], False)
    assert report["summary"] == {"expected_translations": 2, "url_supplied": 0, "url_pending": 1, "unobserved": 1}
    assert report["inventory"]["groups"] == [
        {"group_id": "guide", "source_locale": "en", "versions": {"de": None, "en": "https://example.com/guide"}},
    ]
    with pytest.raises(DeliveryError, match="Source locale declarations disagree"):
        inspect_markdown_coverage([translated.replace("translatedFrom: EN", "translatedFrom: FR"),
                                   original.replace("lang: en", "lang: en\nsourceLanguage: en")], ["de"], False)
    with pytest.raises(DeliveryError, match="Repeated lang"):
        inspect_markdown_coverage([translated.replace("lang: de", "lang: de\nlang: it"), original], ["de"], False)
    with pytest.raises(DeliveryError, match="absolute canonical"):
        inspect_markdown_coverage([translated, original.replace("https://example.com/guide", "/guide")], ["de"], False)


def test_markdown_inventory_detects_source_and_translation_drift_against_exact_bytes():
    source = "\ufeff---\r\nlang: en\r\nsourceSlug: guide\r\n---\r\n\r\n# Guide\r\n"
    body = "\r\n# Titres et café\r\n"
    source_hash = sha256(source.encode("utf-8")).hexdigest()
    translation_hash = sha256(body.encode("utf-8")).hexdigest()
    header = ("---\r\nlang: fr\r\nsourceSlug: guide\r\ntranslatedFrom: en\r\n"
              f"sourceHash: '{source_hash.upper()}'\r\ntranslationHash: '{translation_hash}'\r\n---\r\n")

    def revisions(current_source, translation):
        result = inspect_markdown_coverage([translation, current_source], ["fr"], False)
        row, = result["revision_checks"]
        return row["source_file_sha256"], row["translations"]["fr"]

    actual, report = revisions(source, header + body)
    assert actual == source_hash
    assert report == {"source_revision": "matches", "translation_body": "matches", "body_sha256": translation_hash}

    _, report = revisions(source.replace("# Guide", "# New guide"), header + body.replace("café", "thé"))
    assert report["source_revision"] == "changed" and report["translation_body"] == "changed"
    _, report = revisions(source, header.replace(source_hash.upper(), "legacy") + body)
    assert report["source_revision"] == "invalid_hash" and report["translation_body"] == "matches"

    without_hashes = "---\nlang: fr\nsourceSlug: guide\ntranslatedFrom: en\n---\n"
    _, report = revisions(source, without_hashes + body)
    assert report["source_revision"] == report["translation_body"] == "unrecorded"


def test_locale_sitemaps_check_cross_origin_return_links_and_leave_canonicals_unverified():
    en, de = "https://example.com/en/guide", "https://example.de/ratgeber?q=1&b=2"
    group = TranslationGroup.model_validate({
        "group_id": "guide", "source_locale": "en",
        "variants": [{"locale": "en", "url": en}, {"locale": "de", "url": de},
                     {"locale": "fr", "url": "https://example.fr/guide"}],
    })
    en_xml = f"""<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
                        xmlns:html="http://www.w3.org/1999/xhtml">
      <url><loc>{en}</loc>
        <html:link rel="alternate" hreflang="en" href="{en}"/>
        <html:link rel="alternate" hreflang="de" href="{de.replace('&', '&amp;')}"/>
      </url></urlset>"""
    de_xml = f"""<urlset xmlns:xhtml="http://www.w3.org/1999/xhtml">
      <url><loc>{de.replace('&', '&amp;')}</loc>
        <xhtml:link rel="alternate" hreflang="de" href="{de.replace('&', '&amp;')}"/>
        <xhtml:link rel="alternate" hreflang="en" href="/guide"/>
        <link rel="alternate" hreflang="en" href="{en}"/>
      </url></urlset>"""
    report = inspect_locale_sitemaps(group, [en_xml, de_xml])
    assert report["sitemap_pages"] == {"en": en, "de": de}
    findings = {(item["locale"], item["issue"], item.get("alternate")) for item in report["findings"]}
    assert ("de", "missing_alternate", "en") in findings
    assert ("de", "invalid_sitemap_alternate", None) in findings
    assert ("fr", "alternates_unverified", None) in findings
    assert ("en", "canonical_unverified", None) in findings
    assert ("en", "alternate_mismatch", "de") not in findings
    assert group.variants[0].alternates is None

    with pytest.raises(DeliveryError, match="one sitemap entry"):
        inspect_locale_sitemaps(group, [en_xml, en_xml])
    with pytest.raises(DeliveryError, match="URL sets"):
        inspect_locale_sitemaps(group, [f"<sitemapindex><sitemap><loc>{en}</loc></sitemap></sitemapindex>"])
    with pytest.raises(DeliveryError, match="without a document type"):
        inspect_locale_sitemaps(group, ["<!DOCTYPE urlset>" + en_xml])
