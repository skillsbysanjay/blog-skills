"""Preserve source lineage when using research exported from a notebook."""

from collections import Counter
from datetime import date as Date
from math import log1p
import re
from typing import Annotated, Any
from unicodedata import normalize

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints

from server.delivery_core import DeliveryError


RecordID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][-A-Za-z0-9_]{0,59}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Excerpt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
NotebookQuestion = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
MAX_NOTEBOOK_FILE_BYTES = 512 * 1024
MAX_NOTEBOOK_EXCERPT_BYTES = 1024 * 1024
MAX_PASSAGE_RESULTS = 20
WORDS = re.compile(r"[^\W_]+", re.UNICODE)


class NotebookSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: RecordID
    title: Label
    url: HttpUrl | None = None
    document_id: Label | None = None
    document_revision: Label | None = None
    date: Date | None = None


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: RecordID
    locator: Label | None = None
    excerpt: Excerpt | None = None


class NotebookFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: RecordID
    statement: Excerpt
    citations: list[Citation] = Field(default_factory=list, max_length=20)


class NotebookExport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Label
    exported_on: Date | None = None
    sources: list[NotebookSource] = Field(max_length=100)
    findings: list[NotebookFinding] = Field(max_length=100)


def _source_index(export: NotebookExport) -> dict[str, NotebookSource]:
    sources = {source.id: source for source in export.sources}
    if len(sources) != len(export.sources) or len({item.id for item in export.findings}) != len(export.findings):
        raise DeliveryError("Notebook source and finding IDs must be unique within their lists.")
    if any(source.url and (source.url.username is not None or source.url.password is not None)
           for source in sources.values()):
        raise DeliveryError("Source URLs must omit credentials.")
    return sources


def inspect_notebook_export(export: NotebookExport) -> dict[str, Any]:
    sources = _source_index(export)
    results = []
    for finding in export.findings:
        citations = []
        for citation in finding.citations:
            source = sources.get(citation.source_id)
            if source is None:
                status = "unknown_source_id"
            elif not (source.url or source.document_id):
                status = "source_identity_missing"
            elif citation.locator or citation.excerpt:
                status = "traceable_supplied_passage"
            else:
                status = "traceable_source_without_passage"
            citations.append({
                **citation.model_dump(exclude_none=True), "status": status,
                "source": source.model_dump(mode="json", exclude_none=True) if source else None,
            })
        results.append({
            "id": finding.id, "notebook_statement": finding.statement,
            "status": "source_followup_required" if any(item["status"].startswith("traceable_") for item in citations)
            else "no_traceable_citation",
            "citations": citations,
        })

    return {
        "title": export.title,
        "exported_on": export.exported_on.isoformat() if export.exported_on else None,
        "provenance": "user_supplied_export",
        "sources_received": len(sources),
        "findings": results,
    }


def _terms(text: str) -> list[str]:
    return WORDS.findall(normalize("NFKC", text).casefold())


def find_notebook_passages(export: NotebookExport, question: str, limit: int) -> dict[str, Any]:
    """Rank only supplied excerpts linked to an identifiable source."""
    sources = _source_index(export)
    query = _terms(question)
    if not query:
        raise DeliveryError("Supply a question with searchable words.")
    if not 1 <= limit <= MAX_PASSAGE_RESULTS:
        raise DeliveryError(f"Request from 1 to {MAX_PASSAGE_RESULTS} passages.")

    unique: dict[tuple[str, str | None, str], set[str]] = {}
    excluded = 0
    remaining = MAX_NOTEBOOK_EXCERPT_BYTES
    for finding in export.findings:
        for citation in finding.citations:
            if not citation.excerpt:
                continue
            try:
                remaining -= len(citation.excerpt.encode("utf-8"))
            except UnicodeEncodeError as exc:
                raise DeliveryError("Supply UTF-8 notebook excerpts.") from exc
            if remaining < 0:
                raise DeliveryError("The notebook excerpt collection exceeds 1 MiB. Select a smaller export.")
            source = sources.get(citation.source_id)
            if source is None or not (source.url or source.document_id):
                excluded += 1
                continue
            key = (source.id, citation.locator, citation.excerpt)
            unique.setdefault(key, set()).add(finding.id)

    words = set(query)
    candidates = []
    document_frequency = Counter()
    phrase = " ".join(query)
    for key, finding_ids in unique.items():
        tokens = _terms(key[2])
        matched = words.intersection(tokens)
        if matched:
            document_frequency.update(matched)
            exact = f" {phrase} " in f" {' '.join(tokens)} "
            candidates.append((key, finding_ids, matched, exact))

    def rank(candidate):
        _, _, matched, exact = candidate
        relevance = sum(log1p(len(unique) / document_frequency[word]) for word in sorted(matched))
        return exact, len(matched), relevance

    results = []
    for key, finding_ids, matched, exact in sorted(candidates, key=rank, reverse=True)[:limit]:
        source_id, locator, excerpt = key
        results.append({
            "source": sources[source_id].model_dump(mode="json", exclude_none=True),
            "locator": locator,
            "excerpt": excerpt,
            "finding_ids": sorted(finding_ids),
            "matched_terms": sorted(matched),
            "exact_phrase_match": exact,
        })
    return {
        "status": "ok" if results else "no_traceable_matches",
        "title": export.title,
        "exported_on": export.exported_on.isoformat() if export.exported_on else None,
        "provenance": "user_supplied_export",
        "traceable_passage_count": len(unique),
        "excluded_untraceable_excerpts": excluded,
        "matching_passage_count": len(candidates),
        "passages": results,
    }
