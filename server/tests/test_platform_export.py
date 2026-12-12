from datetime import date
import json

from bs4 import BeautifulSoup
import pytest
import yaml

from server.delivery_core import DeliveryError, sha256
from server.locale_audit import TranslationGroup, inspect_markdown_coverage
from server.platform_export import PlatformDraft, PlatformDraftMetadata, format_platform, platform_draft_from_attachment
from server.translation_parity import audit_translation


@pytest.fixture
def draft():
    return PlatformDraft(slug="heading-guide", title="Headings & links", description="A short guide",
                         body="# Structure\n\nUse [the reference](/reference).",
                         published=date(2025, 4, 1), modified=date(2025, 4, 7),
                         canonical="https://example.com/heading-guide",
                         tags=["Markdown"], categories=["Reference"], hero="/images/guide.png", hero_alt="Guide")


@pytest.mark.parametrize(("platform", "suffix", "date_key", "modified_key", "media_key"), [
    ("markdown", ".md", "date", "updated", "image"),
    ("next-mdx", ".mdx", "date", "lastUpdated", "coverImage"),
    ("astro", ".md", "pubDate", "updatedDate", "heroImage"),
    ("hugo", ".md", "date", "lastmod", "images"),
    ("jekyll", ".md", "date", "last_modified_at", "image"),
    ("eleventy", ".md", "date", "lastUpdated", "coverImage"),
    ("gatsby", ".mdx", "date", "lastUpdated", "featuredImage"),
])
def test_platform_frontmatter_and_body(draft, platform, suffix, date_key, modified_key, media_key):
    exported = format_platform(platform, draft)
    header, body = exported["content"].removeprefix("---\n").split("\n---\n", 1)
    metadata = yaml.safe_load(header)
    assert metadata["draft"] is True
    assert metadata["title"] == draft.title and metadata["tags"] == draft.tags
    assert metadata[date_key] == "2025-04-01" and metadata[modified_key] == "2025-04-07"
    assert metadata[media_key] == ([draft.hero] if platform == "hugo" else draft.hero)
    assert exported["filename"].endswith(suffix)
    assert body.strip() == draft.body
    assert "translationKey" not in metadata
    if platform == "eleventy":
        assert metadata["permalink"] is False and metadata["eleventyExcludeFromCollections"] is True
    if platform == "jekyll":
        assert exported["filename"] == "heading-guide.md"


@pytest.mark.parametrize(("platform", "content_field"), [("wordpress", "content"), ("ghost", "html")])
def test_platform_cms_json_always_represents_a_draft(draft, platform, content_field):
    result = format_platform(platform, draft)
    payload = json.loads(result["content"])
    if platform == "ghost":
        payload = payload["posts"][0]
        assert payload["canonical_url"] == str(draft.canonical)
    assert payload["status"] == "draft" and payload["slug"] == draft.slug
    assert BeautifulSoup(payload[content_field], "html.parser").find("a")["href"] == "/reference"
    assert result["editorial_metadata"]["hero_alt"] == "Guide"


def test_static_html_parses_and_filters_active_content(draft):
    result = format_platform("html", draft.model_copy(update={"body": draft.body + "\n\n<script>alert(1)</script>"}))
    doc = BeautifulSoup(result["content"], "html.parser")
    assert doc.title.string == draft.title and doc.article.h1.string == "Structure"
    assert doc.find("script") is None
    assert doc.find("link", rel="canonical")["href"] == str(draft.canonical)


def test_mdx_rejects_expressions_and_body_metadata(draft):
    with pytest.raises(DeliveryError, match="plain Markdown"):
        format_platform("next-mdx", draft.model_copy(update={"body": "# Code\n\n{x()}"}))
    with pytest.raises(DeliveryError, match="metadata"):
        format_platform("astro", draft.model_copy(update={"body": "---\ntitle: A\n---\n# B"}))


@pytest.mark.parametrize(("source", "message"), [
    (b"\xff", "UTF-8"),
    (b"---\ntitle: Unclosed\n# Body", "matching delimiter"),
    (b"---\n- one\n- two\n---\n# Body", "mapping"),
    (b"---\ntitle: [unclosed\n---\n# Body", "valid YAML"),
    (b"---\ntitle: Empty\n---\n\n", "no Markdown body"),
])
def test_attachment_export_rejects_invalid_draft_inputs(source, message):
    approved = PlatformDraftMetadata(slug="fixture", title="Approved")
    with pytest.raises(DeliveryError, match=message):
        platform_draft_from_attachment(source, approved, None)


@pytest.fixture
def translation_group():
    return TranslationGroup(
        group_id="headings", source_locale="en", default_url="https://example.com/choose-language",
        variants=[{"locale": "en", "url": "https://example.com/heading-guide"},
                  {"locale": "fr-ca", "url": "https://example.com/fr/titres?a=1&b=2"},
                  {"locale": "de"}],
    )


def test_localized_html_exports_reciprocal_head_tags(draft, translation_group):
    for locale, expected_url, heading in (
        ("en", "https://example.com/heading-guide", "Structure"),
        ("fr-CA", "https://example.com/fr/titres?a=1&b=2", "Les titres"),
    ):
        localized = draft.model_copy(update={"locale": locale, "translation_group": translation_group,
                                             "canonical": None, "body": f"# {heading}\n\n[Reference](/ref)."})
        result = format_platform("html", localized)
        doc = BeautifulSoup(result["content"], "html.parser")
        assert doc.html["lang"] == locale and doc.article.h1.string == heading
        assert doc.article.a["href"] == "/ref"
        assert doc.find("meta", attrs={"name": "robots"})["content"] == "noindex"
        assert doc.find("link", rel="canonical")["href"] == expected_url
        assert {tag["hreflang"]: tag["href"] for tag in doc.select("link[hreflang]")} == {
            "en": "https://example.com/heading-guide", "fr-CA": "https://example.com/fr/titres?a=1&b=2",
            "x-default": "https://example.com/choose-language",
        }


def test_localized_platform_drafts_preserve_portable_metadata(draft, translation_group):
    draft = draft.model_copy(update={"locale": "fr-ca", "translation_group": translation_group, "canonical": None})
    astro = format_platform("astro", draft)
    ghost = format_platform("ghost", draft)
    wordpress = format_platform("wordpress", draft)
    frontmatter = yaml.safe_load(astro["content"].split("---\n", 2)[1])
    post, = json.loads(ghost["content"])["posts"]
    assert post["canonical_url"] == frontmatter["canonical"] == "https://example.com/fr/titres?a=1&b=2"
    assert frontmatter["draft"] is True and frontmatter["lang"] == "fr-CA"
    assert frontmatter["hreflang"] == wordpress["editorial_metadata"]["hreflang"]
    assert "hreflang" not in json.loads(wordpress["content"])


def test_hugo_exports_share_a_native_translation_key_across_localized_slugs(draft, translation_group):
    english = draft.model_copy(update={"translation_group": translation_group})
    french = english.model_copy(update={"slug": "titres", "title": "Les titres", "locale": "fr-CA", "canonical": None})
    variants = [format_platform("hugo", post) for post in (english, french)]
    assert [variant["filename"] for variant in variants] == ["heading-guide-hugo.md", "titres-hugo.md"]
    headers = [yaml.safe_load(variant["content"].split("---\n", 2)[1]) for variant in variants]
    for header, locale in zip(headers, ("en", "fr-CA"), strict=True):
        assert header["translationKey"] == header["translationGroupId"] == "headings"
        assert header["lang"] == locale and header["draft"] is True
        assert header["canonical"] == header["hreflang"][locale]
        assert "de" not in header["hreflang"]
    assert headers[0]["hreflang"] == headers[1]["hreflang"]
    astro_header = yaml.safe_load(format_platform("astro", french)["content"].split("---\n", 2)[1])
    assert "translationKey" not in astro_header


def test_translation_group_rejects_unmapped_locale_and_conflicting_canonical(draft, translation_group):
    draft = draft.model_copy(update={"translation_group": translation_group})
    with pytest.raises(DeliveryError, match="destination URL"):
        format_platform("html", draft.model_copy(update={"locale": "de"}))
    with pytest.raises(DeliveryError, match="canonical must match"):
        format_platform("html", draft.model_copy(update={"locale": "fr-CA"}))


def test_localized_markdown_exports_can_rebuild_the_locale_inventory(draft, translation_group):
    original = draft.model_copy(update={"translation_group": translation_group})
    french = original.model_copy(update={"locale": "fr-CA", "canonical": None})
    markdowns = [format_platform("astro", post)["content"] for post in (french, original)]
    report = inspect_markdown_coverage(markdowns, ["fr-ca", "de"], True)
    assert report["summary"] == {"expected_translations": 2, "url_supplied": 1, "url_pending": 0, "missing": 1}
    row, = report["inventory"]["groups"]
    assert row["group_id"] == translation_group.group_id and row["source_locale"] == "en"
    assert row["versions"]["fr-CA"] == "https://example.com/fr/titres?a=1&b=2"


def test_localized_export_records_the_approved_source_and_exact_emitted_body(draft, translation_group):
    english = draft.model_copy(update={"translation_group": translation_group})
    source = "\ufeff" + format_platform("astro", english)["content"].replace("\n", "\r\n")
    approved = sha256(source.encode("utf-8"))
    french = PlatformDraft.model_validate({**english.model_dump(), "locale": "fr-CA", "canonical": None,
                                          "body": "\r\n# Titres\r\n\r\nTexte.\r\n", "translation_source_sha256": approved.upper()})

    for platform in ("markdown", "hugo", "astro", "next-mdx"):
        formatted = format_platform(platform, french)
        _, header, body = formatted["content"].split("---\n", 2)
        metadata = yaml.safe_load(header)
        assert metadata["sourceHash"] == approved
        assert metadata["translationHash"] == sha256(body.encode("utf-8"))
        assert formatted["editorial_metadata"]["translationHash"] == metadata["translationHash"]
        audited = inspect_markdown_coverage([source, formatted["content"]], ["fr-CA"], True)
        revision, = audited["revision_checks"]
        assert revision["translations"]["fr-CA"]["source_revision"] == "matches"
        assert revision["translations"]["fr-CA"]["translation_body"] == "matches"

    changed = inspect_markdown_coverage([source.replace("Use", "See"), formatted["content"].replace("Texte.", "Texte révisé.")],
                                        ["fr-CA"], True)["revision_checks"][0]["translations"]["fr-CA"]
    assert changed["source_revision"] == changed["translation_body"] == "changed"
    cms_metadata = format_platform("ghost", french)["editorial_metadata"]
    assert cms_metadata["sourceHash"] == approved and cms_metadata["translationGroupId"] == "headings"
    assert "translationHash" not in cms_metadata


def test_translation_source_hash_requires_a_target_locale_and_keeps_legacy_request_hashes(draft, translation_group):
    assert "translation_source_sha256" not in draft.model_dump(mode="json")
    assert "translation_source_sha256" not in PlatformDraftMetadata(slug="guide", title="Guide").model_dump(mode="json")
    with_hash = draft.model_copy(update={"translation_source_sha256": "a" * 64})
    for group in (None, translation_group):
        with pytest.raises(DeliveryError, match="only for a target locale"):
            format_platform("markdown", with_hash.model_copy(update={"translation_group": group}))


def test_structured_data_preserves_localized_values_across_exports(draft):
    markup_like_title = "Titres café </script><em>sample</em>"
    schema = {"@context": "https://schema.org", "@type": "BlogPosting",
              "headline": markup_like_title, "inLanguage": "fr-CA"}
    english = draft.model_copy(update={"json_ld": json.dumps({**schema, "headline": "Headings", "inLanguage": "en"})})
    french = draft.model_copy(update={"json_ld": json.dumps(schema), "locale": "fr-CA"})
    preview = BeautifulSoup(format_platform("html", french)["content"], "html.parser")
    data, = preview.select("script[type='application/ld+json']")
    assert data.parent == preview.head and json.loads(data.string) == schema
    assert preview.find("em") is None

    english_md = format_platform("markdown", english)["content"]
    french_md = format_platform("markdown", french)["content"]
    assert not audit_translation(english_md, french_md, {})["schema_type_shape_changed"]
    assert audit_translation(english_md, french_md.replace("BlogPosting", "Article"), {})["schema_type_shape_changed"]
    wordpress = format_platform("wordpress", french)
    assert json.loads(wordpress["editorial_metadata"]["json_ld"]) == schema
    assert "json_ld" not in json.loads(wordpress["content"])


@pytest.mark.parametrize("source", ["[", '"BlogPosting"', '{"headline":NaN}', '["node"]'])
def test_platform_export_rejects_invalid_json_ld(draft, source):
    draft = draft.model_copy(update={"json_ld": source})
    with pytest.raises(DeliveryError, match="JSON-LD"):
        format_platform("html", draft)
