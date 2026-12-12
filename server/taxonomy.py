"""Measure tag and category usage in a supplied CMS inventory."""

from collections import Counter, defaultdict
from typing import Annotated, Any, Literal
import unicodedata

from pydantic import BaseModel, Field, StringConstraints

from server.delivery_core import DeliveryError


Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Kind = Literal["tag", "category"]


class TermKey(BaseModel):
    kind: Kind
    id: Identifier

    def key(self) -> tuple[Kind, str]:
        return self.kind, self.id


class TaxonomyTerm(TermKey):
    name: Identifier
    slug: Identifier


class PostTerms(BaseModel):
    post_id: Identifier
    terms: list[TermKey] | None = Field(default=None, max_length=200)


class TaxonomyInventory(BaseModel):
    terms: list[TaxonomyTerm] = Field(max_length=5000)
    posts: list[PostTerms] = Field(max_length=5000)
    complete_posts: bool = False
    thin_below: Annotated[int, Field(ge=2, le=50)] = 3


def _normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def inspect_taxonomy(inventory: TaxonomyInventory) -> dict[str, Any]:
    terms = {term.key(): term for term in inventory.terms}
    if len(terms) != len(inventory.terms):
        raise DeliveryError("Each taxonomy kind and term ID pair must be unique.")
    if len({post.post_id for post in inventory.posts}) != len(inventory.posts):
        raise DeliveryError("Inventory contains a repeated post ID.")

    names: dict[tuple[Kind, str], list[str]] = defaultdict(list)
    slugs: dict[tuple[Kind, str], list[str]] = defaultdict(list)
    for term in inventory.terms:
        names[(term.kind, _normalized(term.name))].append(term.id)
        slugs[(term.kind, _normalized(term.slug))].append(term.id)

    counts = Counter()
    unknown = []
    unchecked = []
    for post in inventory.posts:
        if post.terms is None:
            unchecked.append(post.post_id)
            continue
        for kind, term_id in sorted({term.key() for term in post.terms}):
            if (kind, term_id) in terms:
                counts[(kind, term_id)] += 1
            else:
                unknown.append({"post_id": post.post_id, "kind": kind, "term_id": term_id})

    complete = inventory.complete_posts and not unchecked
    usage = [{**term.model_dump(), "known_posts": counts[key]} for key, term in sorted(terms.items())]
    return {
        "terms": usage,
        "posts_supplied": len(inventory.posts),
        "complete_assignment_coverage": complete,
        "posts_without_assignment_data": sorted(unchecked),
        "unlisted_assignments": unknown,
        "unused_candidates": [term for term in usage if term["known_posts"] == 0] if complete else None,
        "thin_candidates": [term for term in usage if 0 < term["known_posts"] < inventory.thin_below]
        if complete else None,
        "duplicate_candidates": [
            {"kind": kind, "field": field, "value": value, "term_ids": sorted(ids)}
            for field, index in (("name", names), ("slug", slugs))
            for (kind, value), ids in sorted(index.items()) if len(ids) > 1
        ],
    }
