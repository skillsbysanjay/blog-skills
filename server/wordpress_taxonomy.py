"""Preview, apply and restore reviewed WordPress taxonomy assignments."""

from __future__ import annotations

import argparse
import hmac
import json
import os
from pathlib import Path
from typing import Annotated, Literal

import httpx
from pydantic import (
    BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, ValidationError, field_validator, model_validator,
)

from server.delivery_core import DeliveryError, json_bytes, sha256


Taxonomy = Literal["tags", "categories"]
TermID = Annotated[int, Field(strict=True, ge=1, le=2**53 - 1)]
Slug = Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=120)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class TermSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    taxonomy: Taxonomy
    slug: Slug
    name: Name


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    post_id: TermID
    additions: list[TermSpec] = Field(min_length=1, max_length=30)


class TaxonomySnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tags: list[TermID] = Field(max_length=200)
    categories: list[TermID] = Field(max_length=200)

    @field_validator("tags", "categories")
    @classmethod
    def sorted_unique(cls, values: list[int]) -> list[int]:
        return sorted(set(values))


class BoundTerm(TermSpec):
    existing_id: TermID | None = None


class ApprovedPost(BaseModel):
    model_config = ConfigDict(extra="forbid")
    post_id: TermID
    before: TaxonomySnapshot
    additions: list[BoundTerm] = Field(min_length=1, max_length=30)


class BoundSite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site: HttpUrl

    @field_validator("site")
    @classmethod
    def site_url(cls, url: HttpUrl) -> HttpUrl:
        if (url.scheme != "https" or url.username is not None or url.password is not None
                or url.query is not None or url.fragment is not None):
            raise ValueError("Use the WordPress site's HTTPS base URL without credentials, query or fragment.")
        return url


class WordPressPlan(BoundSite):
    posts: list[ApprovedPost] = Field(min_length=1, max_length=20)


class AppliedPost(BaseModel):
    model_config = ConfigDict(extra="forbid")
    post_id: TermID
    status: Literal["verified", "already_applied", "write_attempted"]
    previous_assignments: TaxonomySnapshot
    expected_assignments: TaxonomySnapshot | None = None


class ApplyReceipt(BoundSite):
    model_config = ConfigDict(extra="ignore")
    status: Literal["complete", "stopped"]
    approval_sha256: Digest
    posts: list[AppliedPost] = Field(max_length=20)


class RestorePost(BaseModel):
    model_config = ConfigDict(extra="forbid")
    post_id: TermID
    expected_assignments: TaxonomySnapshot
    restore_assignments: TaxonomySnapshot

    @model_validator(mode="after")
    def check_restoration(self) -> RestorePost:
        expected = self.expected_assignments
        original = self.restore_assignments
        if (original == expected or not set(original.tags).issubset(expected.tags)
                or not set(original.categories).issubset(expected.categories)):
            raise ValueError("Rollback can only remove assignments added by the recorded change.")
        return self


class WordPressRollback(BoundSite):
    operation: Literal["wordpress_taxonomy_rollback"] = "wordpress_taxonomy_rollback"
    original_approval_sha256: Digest
    posts: list[RestorePost] = Field(min_length=1, max_length=20)


class WordPress:
    def __init__(self, http: httpx.Client, site: HttpUrl):
        self.http = http
        self.site = BoundSite.site_url(site)
        self.api = str(self.site).rstrip("/") + "/wp-json/wp/v2"

    def _call(self, method: str, endpoint: str, *, params=None, body=None):
        try:
            with self.http.stream(method, f"{self.api}/{endpoint}", params=params, json=body,
                                  timeout=15, follow_redirects=False) as response:
                if response.status_code not in (200, 201):
                    raise DeliveryError(f"WordPress returned HTTP {response.status_code}.")
                data = bytearray()
                for chunk in response.iter_bytes(chunk_size=8192):
                    data.extend(chunk)
                    if len(data) > 1_000_000:
                        raise DeliveryError("WordPress response exceeded the local limit.")
            return json.loads(data)
        except httpx.HTTPError as exc:
            raise DeliveryError("Could not reach WordPress. Re-check current assignments before retrying.") from exc
        except (ValueError, RecursionError) as exc:
            if isinstance(exc, DeliveryError):
                raise
            raise DeliveryError("WordPress returned an unreadable response.") from exc

    def post(self, post_id: int) -> TaxonomySnapshot:
        result = self._call("GET", f"posts/{post_id}", params={"context": "edit", "_fields": "id,tags,categories"})
        try:
            if result["id"] != post_id:
                raise ValueError("Wrong post ID.")
            return TaxonomySnapshot(tags=result["tags"], categories=result["categories"])
        except (KeyError, TypeError, ValidationError, ValueError) as exc:
            raise DeliveryError(f"WordPress returned unexpected taxonomy fields for post {post_id}.") from exc

    def term(self, spec: TermSpec) -> int | None:
        response = self._call("GET", spec.taxonomy,
                              params={"slug": spec.slug, "per_page": 2, "_fields": "id,name,slug"})
        if not isinstance(response, list) or len(response) > 1:
            raise DeliveryError(f"WordPress term lookup was ambiguous for {spec.slug}.")
        return self._matching_term(response[0], spec) if response else None

    @staticmethod
    def _matching_term(response, spec: TermSpec) -> int:
        from html import unescape

        try:
            term_id, name, slug = response["id"], response["name"], response["slug"]
            if type(term_id) is int and 1 <= term_id <= 2**53 - 1 and slug == spec.slug and unescape(name) == spec.name:
                return term_id
        except (KeyError, TypeError, AttributeError):
            pass
        raise DeliveryError(f"WordPress term {spec.slug} differs from the requested name or slug.")

    def create_term(self, spec: TermSpec) -> int:
        return self._matching_term(self._call("POST", spec.taxonomy, body={"name": spec.name, "slug": spec.slug}), spec)

    def set_terms(self, post_id: int, changes: dict[str, list[int]]) -> None:
        self._call("POST", f"posts/{post_id}", body=changes)


def _check_post_ids(post_ids: list[int]) -> None:
    if not 1 <= len(post_ids) <= 20 or len(set(post_ids)) != len(post_ids):
        raise DeliveryError("Supply between one and twenty distinct posts.")


def _check_terms(posts: list[Assignment] | list[ApprovedPost]) -> None:
    _check_post_ids([post.post_id for post in posts])
    seen = {}
    for post in posts:
        local = set()
        for term in post.additions:
            label = term.taxonomy, term.slug
            identity = term.name, getattr(term, "existing_id", None)
            if label in local or (label in seen and seen[label] != identity):
                raise DeliveryError("Use one consistent term definition per taxonomy and slug.")
            local.add(label)
            seen[label] = identity


def preview_plan(cms: WordPress, assignments: list[Assignment]) -> dict:
    _check_terms(assignments)
    posts = []
    for assignment in assignments:
        before = cms.post(assignment.post_id)
        terms = [BoundTerm(**item.model_dump(), existing_id=cms.term(item)) for item in assignment.additions]
        posts.append(ApprovedPost(post_id=assignment.post_id, before=before, additions=terms))
    plan = WordPressPlan(site=cms.site, posts=posts)
    content = plan.model_dump(mode="json")
    return {"status": "approval_required", "plan": content, "approval_sha256": sha256(json_bytes(content))}


def apply_plan(cms: WordPress, plan: WordPressPlan, approval: str) -> dict:
    _check_terms(plan.posts)
    expected = sha256(json_bytes(plan.model_dump(mode="json")))
    if cms.site != plan.site or not approval.isascii() or not hmac.compare_digest(approval, expected):
        raise DeliveryError("The plan, WordPress site and approval digest must match.")
    changed = []
    created = []
    receipt = {"site": str(cms.site), "approval_sha256": expected, "posts": changed, "created_terms": created}
    try:
        for post in plan.posts:
            current = cms.post(post.post_id)
            before = post.before.model_dump()
            after = {key: set(ids) for key, ids in before.items()}
            requested = [(item, cms.term(item)) for item in post.additions]
            for item, current_id in requested:
                if item.existing_id is not None and current_id != item.existing_id:
                    raise DeliveryError(f"WordPress term {item.slug} changed after approval.")
                if current_id:
                    after[item.taxonomy].add(current_id)
            expected_terms = TaxonomySnapshot(**{key: sorted(ids) for key, ids in after.items()})
            if current == expected_terms and all(current_id for _, current_id in requested):
                changed.append({"post_id": post.post_id, "status": "already_applied", "previous_assignments": before})
                continue
            if current != post.before:
                raise DeliveryError(f"Taxonomy assignments for post {post.post_id} changed after approval.")
            for item, current_id in requested:
                if current_id is None:
                    current_id = cms.create_term(item)
                    created.append({"taxonomy": item.taxonomy, "slug": item.slug, "id": current_id})
                after[item.taxonomy].add(current_id)
            if cms.post(post.post_id) != post.before:
                raise DeliveryError(f"Taxonomy assignments for post {post.post_id} changed while preparing terms.")
            desired = {key: sorted(ids) for key, ids in after.items()}
            payload = {key: ids for key, ids in desired.items() if ids != before[key]}
            if payload:
                entry = {"post_id": post.post_id, "status": "write_attempted", "previous_assignments": before,
                         "expected_assignments": desired}
                changed.append(entry)
                cms.set_terms(post.post_id, payload)
                if cms.post(post.post_id).model_dump() != desired:
                    raise DeliveryError(f"WordPress verification disagreed with the plan for post {post.post_id}.")
                entry["status"] = "verified"
    except DeliveryError as exc:
        return {"status": "stopped", "message": str(exc), **receipt}
    return {"status": "complete", **receipt}


def preview_rollback(cms: WordPress, receipt: ApplyReceipt) -> dict:
    if cms.site != receipt.site:
        raise DeliveryError("The apply receipt belongs to a different WordPress site.")
    if not receipt.posts:
        return {"status": "nothing_to_restore", "excluded": []}
    _check_post_ids([post.post_id for post in receipt.posts])
    posts = []
    excluded = []
    for entry in receipt.posts:
        if entry.status != "verified":
            excluded.append({"post_id": entry.post_id, "reason": entry.status})
            continue
        if entry.expected_assignments is None:
            raise DeliveryError(f"The apply receipt lacks the verified assignments for post {entry.post_id}.")
        try:
            post = RestorePost(post_id=entry.post_id, expected_assignments=entry.expected_assignments,
                               restore_assignments=entry.previous_assignments)
        except ValidationError as exc:
            raise DeliveryError(f"The receipt for post {entry.post_id} does not describe an additive change.") from exc
        current = cms.post(post.post_id)
        if current == post.restore_assignments:
            excluded.append({"post_id": post.post_id, "reason": "already_restored"})
        elif current == post.expected_assignments:
            posts.append(post)
        else:
            raise DeliveryError(f"Taxonomy assignments for post {post.post_id} changed since the apply receipt.")
    if not posts:
        return {"status": "nothing_to_restore", "excluded": excluded}
    plan = WordPressRollback(site=cms.site, original_approval_sha256=receipt.approval_sha256, posts=posts)
    content = plan.model_dump(mode="json")
    return {"status": "approval_required", "plan": content, "approval_sha256": sha256(json_bytes(content)),
            "excluded": excluded}


def apply_rollback(cms: WordPress, plan: WordPressRollback, approval: str) -> dict:
    _check_post_ids([post.post_id for post in plan.posts])
    digest = sha256(json_bytes(plan.model_dump(mode="json")))
    if cms.site != plan.site or not approval.isascii() or not hmac.compare_digest(approval, digest):
        raise DeliveryError("The rollback plan, WordPress site and approval digest must match.")
    completed = []
    receipt = {"site": str(cms.site), "approval_sha256": digest,
               "original_approval_sha256": plan.original_approval_sha256, "posts": completed}
    try:
        for post in plan.posts:
            if cms.post(post.post_id) not in (post.expected_assignments, post.restore_assignments):
                raise DeliveryError(f"Taxonomy assignments for post {post.post_id} changed after rollback preview.")
        for post in plan.posts:
            current = cms.post(post.post_id)
            if current == post.restore_assignments:
                completed.append({"post_id": post.post_id, "status": "already_restored"})
                continue
            if current != post.expected_assignments:
                raise DeliveryError(f"Taxonomy assignments for post {post.post_id} changed before rollback.")
            restored = post.restore_assignments.model_dump()
            payload = {name: ids for name, ids in restored.items() if ids != getattr(current, name)}
            entry = {"post_id": post.post_id, "status": "write_attempted"}
            completed.append(entry)
            cms.set_terms(post.post_id, payload)
            if cms.post(post.post_id) != post.restore_assignments:
                raise DeliveryError(f"WordPress verification disagreed with the rollback for post {post.post_id}.")
            entry["status"] = "restored"
    except DeliveryError as exc:
        return {"status": "stopped", "message": str(exc), **receipt}
    return {"status": "complete", **receipt}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", required=True, help="Explicitly confirmed HTTPS WordPress installation URL.")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--preview", type=Path, help="JSON list of post IDs and proposed tags or categories.")
    actions.add_argument("--apply", type=Path, help="JSON plan object from the reviewed preview.")
    actions.add_argument("--rollback-preview", type=Path, help="JSON receipt from a previous apply command.")
    actions.add_argument("--rollback", type=Path, help="JSON plan from a reviewed rollback preview.")
    parser.add_argument("--approve", help="Exact SHA-256 returned in the apply or rollback preview.")
    args = parser.parse_args()
    if (args.apply or args.rollback) and not args.approve:
        parser.error("Applying a plan requires its explicit approval SHA-256.")
    login = os.environ.get("BLOG_WORDPRESS_USER")
    password = os.environ.get("BLOG_WORDPRESS_APP_PASSWORD")
    if not login or not password:
        parser.error("Configure BLOG_WORDPRESS_USER and BLOG_WORDPRESS_APP_PASSWORD outside this command.")
    try:
        with httpx.Client(auth=(login, password), trust_env=False) as http:
            cms = WordPress(http, HttpUrl(args.site))
            if args.preview:
                incoming = json.loads(args.preview.read_text(encoding="utf-8"))
                if not isinstance(incoming, list):
                    raise ValueError("Expected a list of assignments.")
                result = preview_plan(cms, [Assignment.model_validate(row) for row in incoming])
            elif args.apply:
                plan = WordPressPlan.model_validate_json(args.apply.read_text(encoding="utf-8"))
                result = apply_plan(cms, plan, args.approve)
            elif args.rollback_preview:
                receipt = ApplyReceipt.model_validate_json(args.rollback_preview.read_text(encoding="utf-8"))
                result = preview_rollback(cms, receipt)
            else:
                plan = WordPressRollback.model_validate_json(args.rollback.read_text(encoding="utf-8"))
                result = apply_rollback(cms, plan, args.approve)
    except DeliveryError as exc:
        parser.error(str(exc))
    except (ValueError, OSError, RecursionError):
        parser.error("Verify the site and the format of the local plan file.")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] == "stopped":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
