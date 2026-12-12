from datetime import date

import pytest

from server.delivery_core import DeliveryError
from server.site_audit import (
    MAX_SITEMAP_BYTES, MAX_SNAPSHOT_BYTES, Inventory, PageSnapshot, SearchExport,
    add_snapshot_links, compare_exports, import_sitemap, inspect_inventory,
)


ORIGIN = "https://example.com"


def test_sitemap_urlset_produces_an_incomplete_inventory():
    xml = """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="urn:image">
      <url><loc>https://EXAMPLE.com/guide/?x=1&amp;y=2</loc>
        <image:image><image:loc>https://elsewhere.test/hero.png</image:loc></image:image></url>
      <url><loc>https://example.com/guide?x=1&amp;y=2</loc></url>
      <url><loc>http://example.com/old</loc></url>
      <url><loc>https://sub.example.com/elsewhere</loc></url>
    </urlset>"""
    result = import_sitemap(ORIGIN, xml)
    assert result["entry_count"] == 4
    assert result["duplicate_count"] == 1 and result["out_of_scope_count"] == 2
    assert result["inventory"]["pages"] == [{"url": f"{ORIGIN}/guide/?x=1&y=2", "queries": []}]
    audit = inspect_inventory(Inventory.model_validate(result["inventory"]))
    assert not audit["complete_inventory_declared"]
    assert audit["pages_without_link_data"] == [f"{ORIGIN}/guide?x=1&y=2"]
    assert audit["orphan_candidates"] is None


def test_sitemap_index_reports_exact_child_locations_without_creating_pages():
    result = import_sitemap(ORIGIN, """<sitemapindex>
      <sitemap><loc>https://example.com/child.xml</loc></sitemap>
      <sitemap><loc>https://example.com/child.xml/</loc></sitemap>
      <sitemap><loc>https://elsewhere.test/child.xml</loc></sitemap>
    </sitemapindex>""")
    assert result["child_sitemaps"] == [f"{ORIGIN}/child.xml", f"{ORIGIN}/child.xml/"]
    assert result["out_of_scope_count"] == 1 and "inventory" not in result
    empty = import_sitemap(ORIGIN, "<urlset><url><loc>https://elsewhere.test/</loc></url></urlset>")
    assert empty["status"] == "no_in_scope_entries" and empty["inventory"] is None


@pytest.mark.parametrize(("xml", "error"), [
    ("<!DOCTYPE urlset><urlset />", "document type"),
    ("<urlset>", "valid sitemap XML"),
    ("<rss />", "URL set or sitemap index"),
    ("<urlset><url><loc>/relative</loc></url></urlset>", "entry 1"),
    ("<urlset><url><loc>https://example.com/<b>embedded</b></loc></url></urlset>", "entry 1"),
    ("<urlset />", "1 to 1000 entries"),
    ("<urlset>" + "<url><loc>https://example.com/</loc></url>" * 1001 + "</urlset>", "1 to 1000 entries"),
    ("é" * (MAX_SITEMAP_BYTES // 2 + 1), "512 KiB"),
])
def test_sitemap_rejects_malformed_or_unbounded_input(xml, error):
    with pytest.raises(DeliveryError, match=error):
        import_sitemap(ORIGIN, xml)


def test_snapshot_links_fill_only_supplied_pages_without_changing_scope():
    sitemap = "<urlset>" + "".join(
        f"<url><loc>{ORIGIN}{path}</loc></url>" for path in ("/guides/", "/reference", "/unused")
    ) + "</urlset>"
    inventory = Inventory.model_validate(import_sitemap(ORIGIN, sitemap)["inventory"])
    html = """<base target="_blank"><base href="/docs/"><base href="/wrong/">
        <a href="tips/?x=1&amp;y=2">Tips</a><a href="/reference#part">Reference</a>
        <a href="/reference/">Again</a><a href="/guides/#self">This page</a>
        <script>document.write('<a href="/script">Example</a>')</script>
        <template><a href="/template">Only in template</a></template>
        <noscript><a href="/noscript">Only without scripts</a></noscript>
        <area href="//example.com/map"><a href="https://elsewhere.test/outer">Outside</a>
        <a href="mailto:info@example.com">Email</a>"""
    result = add_snapshot_links(inventory, [PageSnapshot(page_url="/guides/", html=html)])
    assert result["observed_link_counts"] == {f"{ORIGIN}/guides": 3}
    assert result["inventory"]["pages"][0]["internal_links"] == [
        f"{ORIGIN}/docs/tips?x=1&y=2", f"{ORIGIN}/map", f"{ORIGIN}/reference",
    ]
    assert result["audit"]["incoming_links_from_inventory"][f"{ORIGIN}/reference"] == 1
    assert result["audit"]["pages_without_link_data"] == [f"{ORIGIN}/reference", f"{ORIGIN}/unused"]
    assert result["audit"]["orphan_candidates"] is None
    assert inventory.pages[0].internal_links is None


def test_zero_link_snapshot_is_distinct_from_missing_capture():
    inventory = Inventory(origin=ORIGIN, complete_inventory=True, entry_urls=["/guide"], pages=[
        {"url": "/guide", "internal_links": ["/other"]}, {"url": "/other"},
    ])
    result = add_snapshot_links(inventory, [PageSnapshot(page_url="/other", html="<main>A page</main>")])
    assert result["inventory"]["pages"][1]["internal_links"] == []
    assert result["audit"]["pages_without_link_data"] == [] and result["audit"]["orphan_candidates"] == []
    assert result["inventory"]["pages"][0]["internal_links"] == ["/other"]


def test_external_base_keeps_only_links_resolving_back_to_the_origin():
    inventory = Inventory(origin=ORIGIN, pages=[{"url": "/guide"}])
    result = add_snapshot_links(inventory, [PageSnapshot(
        page_url="/guide", html='<base href="https://outside.test/"><a href="relative">X</a>'
        '<a href="https://example.com/back">Back</a>',
    )])
    assert result["inventory"]["pages"][0]["internal_links"] == [f"{ORIGIN}/back"]


def test_snapshot_limits_reject_missing_scope_duplicate_or_truncated_evidence():
    inventory = Inventory(origin=ORIGIN, pages=[{"url": "/guide"}, {"url": "/other"}])
    snapshot = PageSnapshot(page_url="/guide", html="<p>Example</p>")
    for captures, error in [
        ([snapshot.model_copy(update={"page_url": "/unknown"})], "distinct page"),
        ([snapshot, snapshot], "distinct page"),
        ([snapshot.model_copy(update={"html": " "})], "empty"),
        ([snapshot.model_copy(update={"html": "é" * (MAX_SNAPSHOT_BYTES // 2 + 1)})], "256 KiB"),
        ([snapshot.model_copy(update={"html": "".join(f'<a href="/{n}">X</a>' for n in range(251))})],
         "250 distinct"),
    ]:
        with pytest.raises(DeliveryError, match=error):
            add_snapshot_links(inventory, captures)


def test_inventory_counts_distinct_sources_and_labels_overlap_with_intent():
    inventory = Inventory.model_validate({
        "origin": ORIGIN,
        "complete_inventory": True,
        "entry_urls": ["/landing"],
        "pages": [
            {"url": "/", "internal_links": ["/learn/", "/learn#basics", "/not-in-inventory", "https://other.test/a"]},
            {"url": "/learn/", "primary_keyword": " Markdown   Headings ", "queries": ["How to use headings"],
             "search_intent": "tutorial", "internal_links": ["./#heading", "../"]},
            {"url": "/reference", "primary_keyword": "markdown headings", "queries": ["how to use headings"],
             "search_intent": "syntax reference", "internal_links": []},
            {"url": "/landing", "internal_links": []},
        ],
    })
    result = inspect_inventory(inventory)
    assert result["incoming_links_from_inventory"][f"{ORIGIN}/learn"] == 1
    assert result["orphan_candidates"] == [f"{ORIGIN}/reference"]
    assert result["targets_outside_inventory"] == [{"source": ORIGIN, "target": f"{ORIGIN}/not-in-inventory"}]
    keyword, query = result["overlap_candidates"]
    assert keyword["signal"] == "primary_keyword" and keyword["term"] == "markdown headings"
    assert [page["supplied_intent"] for page in query["pages"]] == ["tutorial", "syntax reference"]


def test_coverage_gaps_prevent_orphan_classification():
    inventory = Inventory(origin=ORIGIN, complete_inventory=True, pages=[{"url": "/page"}])
    result = inspect_inventory(inventory)
    assert result["pages_without_link_data"] == [f"{ORIGIN}/page"]
    assert result["orphan_candidates"] is None
    partial = Inventory(origin=ORIGIN, pages=[{"url": "/page", "internal_links": []}])
    assert inspect_inventory(partial)["orphan_candidates"] is None


@pytest.mark.parametrize("url", ["https://other.test/a", "https://user@example.com/a", "/two words"])
def test_inventory_rejects_unusable_page_urls(url):
    with pytest.raises(DeliveryError):
        inspect_inventory(Inventory(origin=ORIGIN, pages=[{"url": url}]))


def export(month, rows):
    return SearchExport(start=date(2025, month, 1), end=date(2025, month, 28),
                        scope="example.com · web · all countries", rows=[
                            {"page": page, "clicks": clicks, "impressions": impressions}
                            for page, clicks, impressions in rows
                        ])


def test_decay_distinguishes_a_real_zero_from_a_missing_row():
    current = export(3, [("/zero/", 0, 400), ("/new", 50, 500)])
    previous = export(2, [("/zero", 100, 800), ("/missing", 90, 400)])
    result = compare_exports(ORIGIN, current, previous, "clicks", 0.2)
    assert result["only_in_current_export"] == [f"{ORIGIN}/new"]
    assert result["only_in_previous_export"] == [f"{ORIGIN}/missing"]
    assert result["shared_page_count"] == 1
    [decline] = result["shared_pages_report"]["decays"]
    assert decline["page"] == f"{ORIGIN}/zero" and decline["decline_percent"] == 100
    assert compare_exports(ORIGIN, export(3, []), previous, "clicks", 0.2)["status"] == "no_comparable_pages"


def test_decay_rejects_noncomparable_windows_and_duplicate_page_totals():
    current = export(3, [("/page", 100, 300)])
    previous = export(2, [("/page", 100, 300)])
    for change, error in [
        ({"scope": "different property"}, "same property"),
        ({"start": date(2025, 2, 28)}, "non-overlapping"),
        ({"end": date(2025, 3, 29)}, "equal length"),
        ({"rows": current.rows * 2}, "Duplicate export page"),
    ]:
        with pytest.raises(DeliveryError, match=error):
            compare_exports(ORIGIN, current.model_copy(update=change), previous, "clicks", 0.2)
