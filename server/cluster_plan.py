"""Validate portable topic clusters and resume one editorial draft at a time."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping
from typing import Annotated, Literal
from urllib.parse import urljoin, urlsplit
from xml.etree.ElementTree import Element, SubElement, tostring

from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field

from scripts.blog_render import _markdown_to_html, _parse_frontmatter
from server.delivery_core import DeliveryError, MAX_MARKDOWN

PostID = Annotated[str, Field(pattern=r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$", max_length=64)]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Label = Annotated[str, Field(min_length=1, max_length=240)]
MAX_CLUSTER_FILES = 10
MAX_CLUSTER_TOTAL_BYTES = 1024 * 1024


class ClusterPost(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: PostID
    title: Label
    primary_keyword: Label
    secondary_keywords: Annotated[list[Label], Field(max_length=20)] = Field(default_factory=list)
    template: Label = "guide"
    word_count_target: Annotated[int, Field(ge=1, le=20_000)] | None = None
    search_volume_estimate: Literal["low", "medium", "high"] | None = None
    links_to: Annotated[list[PostID], Field(max_length=20)] = Field(default_factory=list)
    links_from: Annotated[list[PostID], Field(max_length=20)] = Field(default_factory=list)


class ClusterGroup(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: Label
    intent: Label
    posts: Annotated[list[ClusterPost], Field(min_length=1, max_length=15)]


class ClusterPlan(BaseModel):
    model_config = ConfigDict(extra="ignore")
    seed_keyword: Label
    pillar: ClusterPost
    clusters: Annotated[list[ClusterGroup], Field(min_length=1, max_length=10)]


class DraftRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    post_id: PostID
    markdown_sha256: Digest
    confirmed_url: Annotated[str, Field(max_length=2048)] | None = None


class BatchPause(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    post_id: PostID
    reason: Label


class Checkpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_sha256: Digest
    drafts: Annotated[list[DraftRecord], Field(max_length=31)] = Field(default_factory=list)
    pause: BatchPause | None = None


def normalized(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def plan_hash(plan: ClusterPlan) -> str:
    return hashlib.sha256(json.dumps(plan.model_dump(), sort_keys=True).encode("utf-8")).hexdigest()


def execution_order(plan: ClusterPlan) -> list[tuple[ClusterPost, str]]:
    # Keep the pillar first. Rotate across planned groups in priority order.
    return [(plan.pillar, "pillar")] + [
        (group.posts[index], group.name)
        for index in range(max(len(group.posts) for group in plan.clusters))
        for group in plan.clusters if index < len(group.posts)
    ]


def _group_intents(plan: ClusterPlan) -> dict[str, str]:
    return {post.id: group.intent for group in plan.clusters for post in group.posts}


def validate_cluster(plan: ClusterPlan) -> dict:
    rows = execution_order(plan)
    ids = [post.id for post, _ in rows]
    keywords = [normalized(post.primary_keyword) for post, _ in rows]
    group_names = [normalized(group.name) for group in plan.clusters]
    if len(rows) > 31:
        raise DeliveryError("A cluster can contain one pillar and up to 30 supporting articles.")
    if len(set(id_.lower() for id_ in ids)) != len(ids):
        raise DeliveryError("Post IDs must be unique even if their letter casing differs.")
    if not all(keywords) or len(set(keywords)) != len(keywords):
        raise DeliveryError("Give every article a distinct primary topic or keyword.")
    if not normalized(plan.seed_keyword) or not all(group_names) or len(set(group_names)) != len(group_names):
        raise DeliveryError("Supply a seed keyword and distinct names for the supporting groups.")
    if any(not post.title.strip() or not group.intent.strip() for group in plan.clusters for post in group.posts):
        raise DeliveryError("Every supporting article needs a title and an intent.")
    if not plan.pillar.title.strip():
        raise DeliveryError("The pillar needs a title.")

    edges = set()
    for post, _ in rows:
        for target in post.links_to:
            edges.add((post.id, target))
        for source in post.links_from:
            edges.add((source, post.id))
        if post.id != plan.pillar.id:
            edges.update({(post.id, plan.pillar.id), (plan.pillar.id, post.id)})
    known = set(ids)
    if any(start == end or start not in known or end not in known for start, end in edges):
        raise DeliveryError("Internal link plans must reference two distinct IDs in the cluster.")
    return {
        "plan_sha256": plan_hash(plan),
        "order": [{"post_id": post.id, "title": post.title, "group": group,
                   "draft_filename": f"{post.id.lower()}.md"} for post, group in rows],
        "links": [{"from": start, "to": end} for start, end in sorted(edges)],
    }


def cluster_map(plan: ClusterPlan) -> str:
    graph = validate_cluster(plan)
    rows = graph["order"]
    height = 72 + (len(rows) - 1) * 54
    svg = Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "viewBox": f"0 0 860 {height}",
                          "role": "img", "aria-label": "Topic cluster map"})
    SubElement(svg, "title").text = "Topic cluster map"
    SubElement(svg, "rect", {"width": "860", "height": str(height), "fill": "#f8fafc"})
    positions = {rows[0]["post_id"]: (26, height // 2)}
    positions.update({row["post_id"]: (395, 60 + index * 54) for index, row in enumerate(rows[1:])})
    for link in graph["links"]:
        x, y = positions[link["from"]]
        to_x, to_y = positions[link["to"]]
        bend = min(x, to_x) - 14
        SubElement(svg, "path", {"d": f"M {x} {y} C {bend} {y}, {bend} {to_y}, {to_x} {to_y}",
                                 "fill": "none", "stroke": "#64748b", "stroke-opacity": ".48"})
    for row in rows:
        x, y = positions[row["post_id"]]
        width = 280 if row["group"] == "pillar" else 436
        SubElement(svg, "rect", {"x": str(x), "y": str(y - 19), "width": str(width), "height": "38",
                                "rx": "7", "fill": "#e2e8f0", "stroke": "#64748b"})
        title = "".join(char for char in row["title"] if char.isprintable())
        limit = 30 if row["group"] == "pillar" else 52
        label = title if len(title) <= limit else title[:limit - 1] + "…"
        SubElement(svg, "text", {"x": str(x + 13), "y": str(y + 5), "font-size": "13",
                                 "font-family": "system-ui", "fill": "#0f172a"}).text = label
    return tostring(svg, encoding="unicode")


def confirmed_link(value: str) -> str:
    if not re.fullmatch(r"https://[^\s\\]+", value):
        raise DeliveryError("Supply a confirmed public HTTPS URL for a link that can be inserted.")
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError as exc:
        raise DeliveryError("The confirmed URL is malformed.") from exc
    if not parts.hostname or parts.username or parts.password:
        raise DeliveryError("Confirmed links must be HTTPS URLs without credentials.")
    return value


def cluster_status(plan: ClusterPlan, checkpoint: Checkpoint | None = None) -> dict:
    graph = validate_cluster(plan)
    if checkpoint is None:
        checkpoint = Checkpoint(plan_sha256=graph["plan_sha256"])
    if checkpoint.plan_sha256 != graph["plan_sha256"]:
        raise DeliveryError("The checkpoint belongs to a different plan revision.")
    ordered = graph["order"]
    if [record.post_id for record in checkpoint.drafts] != [
        item["post_id"] for item in ordered[:len(checkpoint.drafts)]
    ]:
        raise DeliveryError("Checkpoint drafts must match a completed prefix of the execution order.")
    completed = {draft.post_id: draft for draft in checkpoint.drafts}
    urls = {post_id: confirmed_link(item.confirmed_url) for post_id, item in completed.items()
            if item.confirmed_url is not None}
    position = len(completed)
    next_post = None
    if checkpoint.pause is not None:
        if position == len(ordered) or checkpoint.pause.post_id != ordered[position]["post_id"]:
            raise DeliveryError("A batch pause must name the next unfinished article.")
    elif position < len(ordered):
        post, group = execution_order(plan)[position]
        next_post = {**post.model_dump(), "group": group, "group_intent": _group_intents(plan).get(post.id),
                     "draft_filename": ordered[position]["draft_filename"]}
    immediate = []
    pending = []
    for edge in graph["links"]:
        source, target = edge["from"], edge["to"]
        if source in completed:
            pending.append({**edge, "target_url": urls.get(target),
                            "action": "review_link" if target in urls else "await_confirmed_url"})
        elif next_post and source == next_post["id"] and target in urls:
            immediate.append({**edge, "target_url": urls[target]})
    return {
        **graph, "checkpoint": checkpoint.model_dump(exclude={"pause"} if checkpoint.pause is None else None),
        "next_post": next_post,
        "known_links_for_next": immediate, "link_review_queue": pending,
        "drafted": position, "total_posts": len(ordered),
    }


def pause_batch(plan: ClusterPlan, checkpoint: Checkpoint | None, pause: BatchPause) -> dict:
    status = cluster_status(plan, checkpoint)
    current = Checkpoint.model_validate(status["checkpoint"])
    if current.pause is not None:
        if current.pause == pause:
            return status
        raise DeliveryError("The batch already has a recorded pause. Review that pause before resuming.")
    return cluster_status(plan, current.model_copy(update={"pause": pause}))


def resume_batch(plan: ClusterPlan, checkpoint: Checkpoint, post_id: str) -> dict:
    cluster_status(plan, checkpoint)
    if checkpoint.pause is None or checkpoint.pause.post_id != post_id:
        raise DeliveryError("Supply the paused checkpoint and the article ID recorded in its pause.")
    return cluster_status(plan, checkpoint.model_copy(update={"pause": None}))


def _draft_inputs(plan: ClusterPlan) -> dict[str, tuple]:
    intents = _group_intents(plan)
    return {
        post.id: (post.model_dump(exclude={"links_to", "links_from", "search_volume_estimate"}), group,
                  intents.get(post.id))
        for post, group in execution_order(plan)
    }


def reconcile_checkpoint(plan: ClusterPlan, revised_plan: ClusterPlan, checkpoint: Checkpoint) -> dict:
    original = cluster_status(plan, checkpoint)
    revised = validate_cluster(revised_plan)
    old_inputs, new_inputs = _draft_inputs(plan), _draft_inputs(revised_plan)
    revised_ids = [row["post_id"] for row in revised["order"]]
    same_seed = normalized(plan.seed_keyword) == normalized(revised_plan.seed_keyword)
    preserved = []
    review = []
    for index, record in enumerate(checkpoint.drafts):
        post_id = record.post_id
        if post_id not in new_inputs:
            reason = "removed_from_plan"
        elif not same_seed or old_inputs[post_id] != new_inputs[post_id]:
            reason = "draft_inputs_changed"
        elif index >= len(revised_ids) or revised_ids[index] != post_id:
            reason = "execution_order_changed"
        elif review:
            reason = "earlier_draft_needs_review"
        else:
            preserved.append(record)
            continue
        review.append({**record.model_dump(), "reason": reason})

    if checkpoint.pause is not None and revised_ids[len(preserved):len(preserved) + 1] != [checkpoint.pause.post_id]:
        raise DeliveryError("Resolve the recorded pause before changing the next unfinished article.")
    current = Checkpoint(plan_sha256=revised["plan_sha256"], drafts=preserved, pause=checkpoint.pause)
    result = cluster_status(revised_plan, current)
    retained_ids = {record.post_id for record in preserved}
    revised_links = {(edge["from"], edge["to"]) for edge in revised["links"]}
    removed_links = [
        {**edge, "action": "review_removed_link"} for edge in original["link_review_queue"]
        if edge["from"] in retained_ids and (edge["from"], edge["to"]) not in revised_links
    ]
    return {
        **result, "previous_plan_sha256": checkpoint.plan_sha256,
        "saved_drafts_to_review": review, "removed_links_to_review": removed_links,
    }


def _link_address(url: str) -> tuple | None:
    try:
        parts = urlsplit(confirmed_link(url))
    except DeliveryError:
        return None
    port = parts.port if parts.port is not None else 443
    return parts.hostname, port, parts.path or "/", parts.query, parts.fragment


def _draft_destinations(markdown: str, public_url: str | None) -> tuple[set[tuple], bool]:
    _, body = _parse_frontmatter(markdown.removeprefix("\ufeff").replace("\r\n", "\n"))
    document = BeautifulSoup(_markdown_to_html(body), "html.parser")
    destinations = set()
    unresolved = False
    for anchor in document.select("a[href]"):
        href = anchor["href"].strip()
        if not href:
            continue
        try:
            if not href.startswith("#") and not urlsplit(href).scheme and not public_url:
                unresolved = True
                continue
            address = _link_address(urljoin(public_url, href) if public_url else href)
        except ValueError:
            continue
        if address is not None:
            destinations.add(address)
    return destinations, unresolved


def _link_checks(status: dict, checkpoint: Checkpoint, markdowns: Mapping[str, str], draft_checks: list[dict]) -> list[dict]:
    draft_states = {check["post_id"]: check["status"] for check in draft_checks}
    public_urls = {draft.post_id: draft.confirmed_url for draft in checkpoint.drafts}
    destinations = {}
    links = []
    for edge in status["link_review_queue"]:
        source, target_url = edge["from"], edge["target_url"]
        if target_url is None:
            result = "await_confirmed_url"
        elif draft_states[source] != "matches":
            result = "draft_differs" if draft_states[source] == "differs" else "unobserved"
        else:
            if source not in destinations:
                destinations[source] = _draft_destinations(markdowns[source], public_urls[source])
            observed, unresolved = destinations[source]
            target = _link_address(target_url)
            present = target is not None and (
                target in observed or (not target[-1] and any(address[:-1] == target[:-1] for address in observed))
            )
            if present:
                result = "present"
            else:
                result = "source_url_needed" if unresolved else "missing"
        links.append({**edge, "status": result})
    return links


def check_cluster_drafts(
    plan: ClusterPlan, checkpoint: Checkpoint, markdowns: Mapping[str, str],
) -> dict:
    status = cluster_status(plan, checkpoint)
    post_ids = [row["post_id"] for row in status["order"]]
    if not markdowns.keys() <= set(post_ids):
        raise DeliveryError("Each supplied draft must use a post ID from the plan.")
    records = {record.post_id: record.markdown_sha256 for record in checkpoint.drafts}
    supplied = {post_id: hashlib.sha256(_draft_bytes(markdown)).hexdigest()
                for post_id, markdown in markdowns.items()}
    checks = []
    for post_id in post_ids:
        expected, actual = records.get(post_id), supplied.get(post_id)
        if actual is None and expected is None:
            continue
        if expected is None:
            result = "unrecorded"
        elif actual is None:
            result = "unobserved"
        else:
            result = "matches" if actual == expected else "differs"
        checks.append({"post_id": post_id, "status": result, "checkpoint_sha256": expected, "supplied_sha256": actual})
    links = _link_checks(status, checkpoint, markdowns, checks)
    return {**status, "draft_checks": checks, "link_checks": links,
            "link_review_queue": [edge for edge in links if edge["status"] != "present"]}


def _draft_bytes(markdown: str) -> bytes:
    try:
        body = markdown.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise DeliveryError("Supply drafts as UTF-8 Markdown.") from exc
    if not markdown.strip() or len(body) > MAX_MARKDOWN:
        raise DeliveryError("Supply a nonempty Markdown draft no larger than 256 KiB.")
    return body


def guard_cluster_pause(checkpoint: Checkpoint | None, post_id: str) -> None:
    if checkpoint and checkpoint.pause and not any(record.post_id == post_id for record in checkpoint.drafts):
        raise DeliveryError("The batch is paused. Resume it explicitly before recording another article.")


def record_draft(
    plan: ClusterPlan, checkpoint: Checkpoint | None, post_id: str, markdown: str, public_url: str | None = None,
    *, expected_previous_sha256: str | None = None,
) -> dict:
    status = cluster_status(plan, checkpoint)
    guard_cluster_pause(checkpoint, post_id)
    body = _draft_bytes(markdown)
    if re.search(r"\[(?:INTERNAL-LINK|IMAGE|CHART)\s*:", markdown, re.IGNORECASE):
        raise DeliveryError("Resolve editorial placeholders before recording this draft.")
    current = Checkpoint.model_validate(status["checkpoint"])
    known = next((record for record in current.drafts if record.post_id == post_id), None)
    digest = hashlib.sha256(body).hexdigest()
    url = confirmed_link(public_url) if public_url else None
    if expected_previous_sha256 is not None and (
        known is None or known.markdown_sha256 != expected_previous_sha256
    ):
        raise DeliveryError("The expected draft digest does not match this checkpoint.")
    if known:
        if known.markdown_sha256 != digest and expected_previous_sha256 is None:
            raise DeliveryError("This article is already recorded with different bytes. Keep a separate revision.")
        if url is not None or known.markdown_sha256 != digest:
            revision = known.model_copy(update={"markdown_sha256": digest, "confirmed_url": url or known.confirmed_url})
            current.drafts = [
                revision if record.post_id == post_id else record for record in current.drafts
            ]
    else:
        if not status["next_post"] or status["next_post"]["id"] != post_id:
            raise DeliveryError("Record the next article in execution order before moving on.")
        current.drafts.append(DraftRecord(post_id=post_id, markdown_sha256=digest, confirmed_url=url))
    result = cluster_status(plan, current)
    if expected_previous_sha256 is not None:
        result["draft_revision"] = {"post_id": post_id, "previous_sha256": expected_previous_sha256,
                                    "current_sha256": digest}
    return result
