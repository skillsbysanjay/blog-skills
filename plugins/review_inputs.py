"""Build the public inputs for the verified-delivery review case."""

import re
from collections.abc import Mapping


REVIEW_SLUG = "core-web-vitals-thresholds"
ARTICLE_SOURCE = f"tests/fixtures/golden_draft/{REVIEW_SLUG}.md"
HERO_SOURCE = "tests/fixtures/golden_draft/review-hero.png"
HERO_CREDIT = "Generated for this test"
HERO_LICENSE = "CC0-1.0"


def review_article(source: bytes) -> bytes:
    # The golden article links to sibling examples. Keep the anchor text for the standalone case.
    markdown = source.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", markdown).encode("utf-8")


def review_entries(source: Mapping[str, bytes]) -> dict[str, bytes]:
    return {
        f"{REVIEW_SLUG}.md": review_article(source[ARTICLE_SOURCE]),
        "hero.png": source[HERO_SOURCE],
        "LICENSE": source["LICENSE"],
        "NOTICE": source["NOTICE"],
    }
