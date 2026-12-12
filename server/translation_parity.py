"""Check protected structure and references in a translated Markdown draft."""

from collections import Counter
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from itertools import count
import json
import re
from typing import Any

from bs4 import BeautifulSoup
import markdown
import yaml

from server.delivery_core import DeliveryError, MAX_MARKDOWN
from scripts.blog_render import _parse_frontmatter


FRONTMATTER = re.compile(r"^---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|$)", re.MULTILINE | re.DOTALL)
LOCALE_FIELDS = {
    "lang", "translationGroupId", "sourceSlug", "sourceLanguage", "translatedFrom", "canonical",
    "sourceHash", "translationHash",
}
SVG_GEOMETRY_ATTRIBUTES = {
    "x", "y", "x1", "y1", "x2", "y2", "width", "height", "viewbox", "preserveaspectratio",
    "cx", "cy", "r", "rx", "ry", "d", "points", "transform",
}
SVG_GEOMETRY_ELEMENTS = {"svg", "g", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "use"}
SVG_TEXT_ELEMENTS = {"text", "title", "desc", "style", "foreignobject"}


def read_locale_frontmatter(raw: str) -> tuple[dict[str, str | None], str]:
    """Read the locale fields and preserve the Markdown body exactly."""
    raw = raw.removeprefix("\ufeff")
    match = FRONTMATTER.match(raw)
    if match is None:
        raise DeliveryError("Supply a YAML frontmatter header.")
    try:
        header = yaml.compose(match[1], Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError, ValueError) as exc:
        raise DeliveryError("Supply valid YAML frontmatter.") from exc
    if not isinstance(header, yaml.MappingNode):
        raise DeliveryError("Supply a YAML mapping as frontmatter.")
    fields: dict[str, str | None] = {}
    for key, value in header.value:
        if not isinstance(key, yaml.ScalarNode) or key.value not in LOCALE_FIELDS:
            continue
        if key.value in fields:
            raise DeliveryError(f"Repeated {key.value} field in frontmatter.")
        if value.tag == "tag:yaml.org,2002:null" and key.value in {"canonical", "sourceHash", "translationHash"}:
            fields[key.value] = None
        elif isinstance(value, yaml.ScalarNode) and value.tag == "tag:yaml.org,2002:str" and value.value.strip():
            fields[key.value] = value.value.strip()
        else:
            raise DeliveryError(f"Supply a non-empty string for {key.value}.")
    return fields, raw[match.end():]


def _translation_frontmatter(raw: str) -> tuple[dict, str]:
    match = FRONTMATTER.match(raw)
    if match is None:
        return _parse_frontmatter(raw)
    try:
        values = yaml.safe_load(match[1])
    except (yaml.YAMLError, RecursionError, ValueError):
        return _parse_frontmatter(raw)
    if isinstance(values, dict):
        return values, raw[match.end():]
    return _parse_frontmatter(raw)


def _svg_geometry(svg) -> tuple:
    geometry = []
    stack = [(svg, False)]
    while stack:
        tag, closing = stack.pop()
        if tag.name in SVG_TEXT_ELEMENTS:
            continue
        if closing:
            geometry.append(("/", tag.name))
            continue
        if tag.name in SVG_GEOMETRY_ELEMENTS:
            # Whitespace and comma separators are interchangeable in SVG
            # coordinate lists. Label text and its positioning are independent.
            attributes = tuple(sorted(
                (name, tuple(re.split(r"[\s,]+", value.strip())))
                for name, value in tag.attrs.items() if name in SVG_GEOMETRY_ATTRIBUTES
            ))
            geometry.append((tag.name, attributes))
            stack.append((tag, True))
        stack.extend((child, False) for child in reversed(tag.find_all(recursive=False)))
    return tuple(geometry)


def _svg_values(svg) -> tuple[tuple[Decimal, ...], ...] | None:
    data = svg.get("data-blog-chart-values")
    if data is None:
        return None
    try:
        rows = json.loads(data, parse_float=Decimal, parse_int=Decimal)
    except (ValueError, ArithmeticError, RecursionError) as exc:
        raise DeliveryError("A chart contains invalid numeric value metadata.") from exc
    if not isinstance(rows, list) or not rows or any(
        not isinstance(row, list) or not row or any(
            not isinstance(value, Decimal) or not value.is_finite() or value < 0 for value in row
        ) for row in rows
    ):
        raise DeliveryError("A chart contains invalid numeric value metadata.")
    return tuple(tuple(row) for row in rows)


def _chart_structure(doc: BeautifulSoup) -> list:
    named = doc.select("[id]")
    ids = Counter(tag["id"] for tag in named)
    unique_targets = {tag["id"]: tag.name for tag in named if ids[tag["id"]] == 1}

    def svg_structure(svg) -> tuple:
        text_elements = tuple(
            any(tag.get_text(strip=True) for tag in svg.find_all(name, recursive=False))
            for name in ("title", "desc")
        )
        references = []
        for attribute in ("aria-labelledby", "aria-describedby"):
            targets = svg.get(attribute, "").split()
            references.append(tuple(unique_targets.get(target) for target in targets))
        return (svg.get("role"), bool(svg.get("aria-label", "").strip()),
                text_elements, tuple(references), _svg_geometry(svg), _svg_values(svg))

    figures = []
    for figure in doc.find_all("figure"):
        svgs = figure.find_all("svg")
        if svgs or "blog-chart" in figure.get("class", []):
            captions = figure.find_all("figcaption", recursive=False)
            figures.append((tuple(bool(caption.get_text(strip=True)) for caption in captions),
                            tuple(svg_structure(svg) for svg in svgs)))
    return figures


def _elements(raw: str) -> tuple[dict, dict[str, list], list]:
    frontmatter, body = _translation_frontmatter(raw)
    html = markdown.markdown(body, extensions=["fenced_code", "tables"])
    doc = BeautifulSoup(html, "html.parser")
    elements = {
        "headings": [tag.name for tag in doc.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])],
        "code": [tag.get_text() for tag in doc.select("code")],
        "links": [tag["href"] for tag in doc.select("a[href]")],
        "images": [tag["src"] for tag in doc.select("img[src]")],
        "tables": [[[bool(cell.get_text(strip=True) or cell.find())
                     for cell in row.find_all(["td", "th"], recursive=False)] for row in table.select("tr")]
                   for table in doc.select("table")],
        "charts": _chart_structure(doc),
    }
    schema_text = [script.string or "" for script in doc.find_all("script", type="application/ld+json")]
    schemas = []
    for key in ("schema", "json_ld", "jsonLd"):
        value = frontmatter.get(key)
        if isinstance(value, (dict, list)):
            schemas.append(value)
        elif isinstance(value, str) and value.lstrip().startswith(("{", "[")):
            schema_text.append(value)
    for text in schema_text:
        try:
            schemas.append(json.loads(text))
        except (ValueError, RecursionError) as exc:
            raise DeliveryError("A supplied Markdown draft contains invalid JSON-LD.") from exc
    return frontmatter, elements, schemas


def _schema_shapes(schemas: list) -> Counter:
    visited = count()

    def shape(value: Any, depth: int, *, literal: bool = False, ordered: bool = False) -> tuple:
        if depth > 64 or next(visited) >= MAX_MARKDOWN:
            raise DeliveryError("A supplied JSON-LD block is too deeply nested or complex to compare.")
        if isinstance(value, dict):
            if any(not isinstance(key, str) for key in value):
                raise DeliveryError("JSON-LD properties must have string names.")
            return ("object", frozenset(
                (key, shape(child, depth + 1,
                            literal=literal or key in {"@context", "@type"},
                            ordered=key in {"@context", "@list"}))
                for key, child in value.items()
            ))
        if isinstance(value, list):
            children = [shape(child, depth + 1, literal=literal) for child in value]
            return ("ordered_array", tuple(children)) if ordered else ("array", frozenset(Counter(children).items()))
        if isinstance(value, (str, date)):
            return ("string", str(value)) if literal else ("string",)
        if value is None:
            return ("null",)
        if isinstance(value, bool):
            return ("boolean", value) if literal else ("boolean",)
        if isinstance(value, (int, float)):
            return ("number", value) if literal else ("number",)
        raise DeliveryError("A supplied JSON-LD block contains an unsupported value.")

    return Counter(shape(value, 0) for value in schemas)


def audit_translation(source: str, translated: str, replacements: Mapping[str, str]) -> dict[str, Any]:
    old_fields, old, old_schemas = _elements(source)
    new_fields, new, new_schemas = _elements(translated)
    categories = [name for name in old if name != "links" and old[name] != new[name]]
    expected_links = Counter(replacements.get(url, url) for url in old["links"])
    actual_links = Counter(new["links"])
    missing = sorted((expected_links - actual_links).elements())
    extra = sorted((actual_links - expected_links).elements())
    return {
        "changed_structure": categories,
        "missing_links": missing,
        "additional_links": extra,
        "missing_original_frontmatter_keys": sorted(str(key) for key in old_fields.keys() - new_fields.keys()),
        "schema_type_shape_changed": _schema_shapes(old_schemas) != _schema_shapes(new_schemas),
    }
