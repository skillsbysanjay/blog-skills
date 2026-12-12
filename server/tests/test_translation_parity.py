import pytest

from server.delivery_core import DeliveryError
from server.translation_parity import audit_translation


SOURCE = """---
lang: en
title: A guide
description: A short guide
---
# A guide

See [reference][ref] and use `hello()`.

![Output](images/output.png)

| Key | Value |
| --- | --- |
| A | B |

<script type="application/ld+json">{"@type":"BlogPosting","author":{"@type":"Person"}}</script>

[ref]: /en/reference
"""


def test_translation_keeps_structure_and_declared_destination():
    translated = SOURCE.replace("A guide", "Eine Anleitung").replace("lang: en", "lang: de").replace(
        "/en/reference", "/de/referenz")
    assert audit_translation(SOURCE, translated, {"/en/reference": "/de/referenz"}) == {
        "changed_structure": [], "missing_links": [], "additional_links": [],
        "missing_original_frontmatter_keys": [], "schema_type_shape_changed": False,
    }


def test_translation_reports_dropped_contents_and_changed_schema():
    translated = SOURCE.replace("# A guide", "## A guide").replace("hello()", "bye()").replace(
        "images/output.png", "images/other.png").replace("description: A short guide\n", "").replace(
        "/en/reference", "/somewhere-else").replace('"Person"', '"Organization"').replace("| A | B |\n", "")
    findings = audit_translation(SOURCE, translated, {})
    assert findings["changed_structure"] == ["headings", "code", "images", "tables"]
    assert findings["missing_links"] == ["/en/reference"]
    assert findings["additional_links"] == ["/somewhere-else"]
    assert findings["missing_original_frontmatter_keys"] == ["description"]
    assert findings["schema_type_shape_changed"]


@pytest.mark.parametrize(("original", "localized", "changed"), [
    ('{"@type":"BlogPosting","author":{"@type":"Person"}}',
     '{"@type":"BlogPosting","publisher":{"@type":"Person"}}', True),
    ('{"@type":"BlogPosting","headline":"Headings"}', '{"@type":"BlogPosting"}', True),
    ('{"@type":"BlogPosting","wordCount":20}', '{"@type":"BlogPosting","wordCount":"20"}', True),
    ('{"@context":"https://schema.org","@type":"BlogPosting","headline":"Headings"}',
     '{"headline":"Titres","@type":"BlogPosting","@context":"https://schema.org"}', False),
    ('{"@context":"https://schema.org","@type":"BlogPosting"}',
     '{"@context":"https://example.org/other-vocabulary","@type":"BlogPosting"}', True),
    ('{"@graph":[{"@type":"BlogPosting"},{"@type":"Person","name":"A"}]}',
     '{"@graph":[{"name":"A","@type":"Person"},{"@type":"BlogPosting"}]}', False),
    ('{"@type":"FAQPage","mainEntity":[{"@type":"Question","name":"How?"}]}',
     '{"@type":"FAQPage","mainEntity":[]}', True),
])
def test_json_ld_checks_named_fields_and_types_while_allowing_localized_values(original, localized, changed):
    source = f'<script type="application/ld+json">{original}</script>'
    translation = f'<script type="application/ld+json">{localized}</script>'
    assert audit_translation(source, translation, {})["schema_type_shape_changed"] is changed


def test_structured_schema_in_frontmatter_preserves_fields():
    source = """---
jsonLd:
  "@type": BlogPosting
  author:
    "@type": Person
    name: A
---
# Headlines
"""
    equivalent = source.replace("# Headlines", "# Titres")
    assert not audit_translation(source, equivalent, {})["schema_type_shape_changed"]
    moved = equivalent.replace("  author:", "  publisher:")
    assert audit_translation(source, moved, {})["schema_type_shape_changed"]


def test_recursive_yaml_schema_is_rejected():
    source = """---
jsonLd: &schema
  "@type": BlogPosting
  author: *schema
---
# Example
"""
    with pytest.raises(DeliveryError, match="too deeply nested or complex"):
        audit_translation(source, source, {})
