"""Plan and replay additive taxonomy changes against captured CMS baselines."""

from __future__ import annotations

import argparse
import hmac
import json
from pathlib import Path
from typing import Annotated, Any, Callable, Literal, Protocol

import httpx
from pydantic import (
    BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, ValidationError, field_validator,
    model_serializer, model_validator,
)

from server.delivery_core import DeliveryError, json_bytes, sha256


Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
Slug = Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=120)]
Provider = Literal["ghost", "shopify", "strapi", "sanity"]
Approval = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
RestoreTags = Callable[[str, "Baseline", list[str]], None]
RollbackOperation = Literal[
    "ghost_taxonomy_rollback", "shopify_taxonomy_rollback", "strapi_taxonomy_rollback", "sanity_taxonomy_rollback",
]
ROLLBACK_OPERATIONS: dict[Provider, RollbackOperation] = {
    "ghost": "ghost_taxonomy_rollback", "shopify": "shopify_taxonomy_rollback", "strapi": "strapi_taxonomy_rollback",
    "sanity": "sanity_taxonomy_rollback",
}


class CMSBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: Provider
    site: HttpUrl
    target: dict[str, Identifier] = Field(default_factory=dict, max_length=10)

    @field_validator("site")
    @classmethod
    def validate_https(cls, site: HttpUrl) -> HttpUrl:
        if (site.scheme != "https" or site.username is not None or site.password is not None
                or site.query is not None or site.fragment is not None):
            raise ValueError("Use the exact CMS HTTPS base URL without credentials, query or fragment.")
        return site


class TagSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slug: Slug
    name: Identifier


class TagAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    post_id: Identifier
    additions: list[TagSpec] = Field(min_length=1, max_length=30)


class Baseline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tags: list[Identifier] = Field(max_length=250)
    revision: Identifier | None = None
    # Strapi can resolve an omitted locale to the site's current default.
    resolved_locale: Identifier | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.resolved_locale is None:
            data.pop("resolved_locale", None)
        return data


class BoundTag(TagSpec):
    existing_id: Identifier | None = None


class PlannedPost(BaseModel):
    model_config = ConfigDict(extra="forbid")
    post_id: Identifier
    before: Baseline
    additions: list[BoundTag] = Field(min_length=1, max_length=30)


class CMSPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    binding: CMSBinding
    posts: list[PlannedPost] = Field(min_length=1, max_length=20)


class AppliedTags(BaseModel):
    model_config = ConfigDict(extra="forbid")
    post_id: Identifier
    status: Literal["already_applied", "write_attempted", "verified"]
    before: Baseline
    expected_tags: list[Identifier] = Field(max_length=250)
    verified_revision: Identifier | None = None
    resolved_locale: Identifier | None = None


class CMSApplyReceipt(BaseModel):
    binding: CMSBinding
    approval_sha256: Approval
    status: Literal["complete", "stopped"]
    posts: list[AppliedTags] = Field(max_length=20)


class RestorePost(BaseModel):
    model_config = ConfigDict(extra="forbid")
    post_id: Identifier
    expected: Baseline
    restore_tags: list[Identifier] = Field(max_length=250)

    def has_recorded_additions(self, provider: Provider) -> bool:
        original, applied = self.restore_tags, self.expected.tags
        if self.expected.revision is None:
            return False
        if provider == "shopify":
            previous = {tag.casefold() for tag in original}
            expected = {tag.casefold() for tag in applied}
            return len(previous) == len(original) and len(expected) == len(applied) and previous < expected
        return len(original) < len(applied) and applied[:len(original)] == original and len(applied) == len(set(applied))


class RollbackPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: RollbackOperation
    binding: CMSBinding
    original_approval_sha256: Approval
    posts: list[RestorePost] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def check_operation_and_additions(self) -> RollbackPlan:
        if self.operation != ROLLBACK_OPERATIONS.get(self.binding.provider):
            raise ValueError("The rollback operation must match the CMS provider.")
        if not all(post.has_recorded_additions(self.binding.provider) for post in self.posts):
            raise ValueError("Rollback requires verified additive changes.")
        return self


class TagAdapter(Protocol):
    binding: CMSBinding

    def post(self, post_id: str) -> Baseline: ...
    def lookup_tag(self, spec: TagSpec) -> str | None: ...
    def create_tag(self, spec: TagSpec) -> str: ...
    def write(self, post_id: str, before: Baseline, tags: list[str]) -> None: ...


def cms_json(client: httpx.Client, method: str, url: str, *, service: str,
             headers: dict | None = None, params: dict | None = None, body: dict | None = None) -> Any:
    try:
        with client.stream(method, url, headers=headers, params=params, json=body,
                           timeout=15, follow_redirects=False) as response:
            if response.status_code not in {200, 201}:
                raise DeliveryError(f"{service} returned HTTP {response.status_code}.")
            data = bytearray()
            for chunk in response.iter_bytes(chunk_size=8192):
                data.extend(chunk)
                if len(data) > 2_000_000:
                    raise DeliveryError(f"{service} response exceeded the local limit.")
        return json.loads(data)
    except httpx.HTTPError as exc:
        raise DeliveryError(f"Could not reach {service}. Review the current assignments before retrying.") from exc
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, DeliveryError):
            raise
        raise DeliveryError(f"{service} returned an unreadable response.") from exc


def _check_posts(posts: list[TagAssignment] | list[PlannedPost]) -> None:
    if not 1 <= len(posts) <= 20 or len({post.post_id for post in posts}) != len(posts):
        raise DeliveryError("Supply one to twenty distinct posts.")
    seen = {}
    for post in posts:
        local = set()
        for tag in post.additions:
            definition = tag.name, getattr(tag, "existing_id", None)
            if tag.slug in local or (tag.slug in seen and seen[tag.slug] != definition):
                raise DeliveryError("Use one consistent tag definition per slug.")
            local.add(tag.slug)
            seen[tag.slug] = definition


def digest(plan: CMSPlan | RollbackPlan) -> str:
    return sha256(json_bytes(plan.model_dump(mode="json")))


def _merge_tags(provider: Provider, tags: list[str]) -> list[str]:
    if provider == "shopify":
        by_name = {}
        for tag in tags:
            by_name.setdefault(tag.casefold(), tag)
        return [by_name[key] for key in sorted(by_name)]
    return list(dict.fromkeys(tags))


def _same_tags(provider: Provider, left: list[str], right: list[str]) -> bool:
    if provider == "shopify":
        return {tag.casefold() for tag in left} == {tag.casefold() for tag in right}
    return left == right


def preview(cms: TagAdapter, assignments: list[TagAssignment]) -> dict:
    _check_posts(assignments)
    posts = [PlannedPost(
        post_id=item.post_id, before=cms.post(item.post_id),
        additions=[BoundTag(**tag.model_dump(), existing_id=cms.lookup_tag(tag)) for tag in item.additions],
    ) for item in assignments]
    plan = CMSPlan(binding=cms.binding, posts=posts)
    return {"status": "approval_required", "approval_sha256": digest(plan), "plan": plan.model_dump(mode="json")}


def apply(cms: TagAdapter, plan: CMSPlan, approval: str) -> dict:
    _check_posts(plan.posts)
    approved_digest = digest(plan)
    if cms.binding != plan.binding or not approval.isascii() or not hmac.compare_digest(approved_digest, approval):
        raise DeliveryError("The exact plan, CMS target and approval digest must match.")
    changes = []
    created = []
    receipt = {"binding": cms.binding.model_dump(mode="json"), "approval_sha256": approved_digest,
               "posts": changes, "created_tags": created}
    try:
        for item in plan.posts:
            current = cms.post(item.post_id)
            if current.resolved_locale != item.before.resolved_locale:
                raise DeliveryError(f"Post {item.post_id} changed locale after approval. Preview the intended locale again.")
            found = [cms.lookup_tag(tag) for tag in item.additions]
            for tag, identity in zip(item.additions, found, strict=True):
                if tag.existing_id is not None and tag.existing_id != identity:
                    raise DeliveryError(f"Tag {tag.slug} changed after approval.")
            before = item.before.tags
            desired = _merge_tags(cms.binding.provider, [*before, *(identity for identity in found if identity is not None)])
            entry = {"post_id": item.post_id, "before": item.before.model_dump()}
            if _same_tags(cms.binding.provider, current.tags, desired) and all(found):
                changes.append({**entry, "status": "already_applied", "expected_tags": desired})
                continue
            if current != item.before:
                raise DeliveryError(f"Post {item.post_id} changed after approval.")
            resolved = []
            for tag, identity in zip(item.additions, found, strict=True):
                if identity is None:
                    identity = cms.create_tag(tag)
                    created.append({"slug": tag.slug, "id": identity})
                resolved.append(identity)
            # Append in plan order even if some terms were already defined.
            desired = _merge_tags(cms.binding.provider, [*before, *resolved])
            if cms.post(item.post_id) != item.before:
                raise DeliveryError(f"Post {item.post_id} changed while preparing terms.")
            entry.update(status="write_attempted", expected_tags=desired)
            changes.append(entry)
            cms.write(item.post_id, item.before, desired)
            verified = cms.post(item.post_id)
            if (verified.resolved_locale != item.before.resolved_locale
                    or not _same_tags(cms.binding.provider, verified.tags, desired)):
                raise DeliveryError(f"Verification disagreed with the approved tags for post {item.post_id}.")
            entry.update(status="verified", verified_revision=verified.revision)
            if verified.resolved_locale is not None:
                entry["resolved_locale"] = verified.resolved_locale
    except DeliveryError as exc:
        return {"status": "stopped", "message": str(exc), **receipt}
    return {"status": "complete", **receipt}


def _verify_rollback_target(cms: TagAdapter, binding: CMSBinding, post_ids: list[str]) -> None:
    if cms.binding.provider not in ROLLBACK_OPERATIONS or cms.binding != binding:
        raise DeliveryError("The rollback must use the recorded CMS provider, site and target settings.")
    if len(set(post_ids)) != len(post_ids):
        raise DeliveryError("Rollback requires distinct posts.")


def _restore_state(cms: TagAdapter, post: RestorePost) -> Baseline | None:
    current = cms.post(post.post_id)
    provider = cms.binding.provider
    if current.resolved_locale != post.expected.resolved_locale:
        raise DeliveryError(f"Post {post.post_id} changed locale since the verified apply.")
    if _same_tags(provider, current.tags, post.restore_tags):
        return None
    if current.revision != post.expected.revision or not _same_tags(provider, current.tags, post.expected.tags):
        raise DeliveryError(f"Post {post.post_id} changed since the verified apply.")
    return current


def preview_tag_rollback(cms: TagAdapter, receipt: CMSApplyReceipt) -> dict:
    _verify_rollback_target(cms, receipt.binding, [post.post_id for post in receipt.posts])
    provider = cms.binding.provider
    posts = []
    excluded = []
    for entry in receipt.posts:
        if entry.status != "verified":
            excluded.append({"post_id": entry.post_id, "reason": entry.status})
            continue
        post = RestorePost(post_id=entry.post_id, restore_tags=entry.before.tags,
                           expected=Baseline(tags=entry.expected_tags, revision=entry.verified_revision,
                                             resolved_locale=entry.resolved_locale))
        if entry.resolved_locale != entry.before.resolved_locale or not post.has_recorded_additions(provider):
            raise DeliveryError(f"The receipt for post {entry.post_id} lacks a verified additive change.")
        if _restore_state(cms, post) is None:
            excluded.append({"post_id": post.post_id, "reason": "already_restored"})
        else:
            posts.append(post)
    if not posts:
        return {"status": "nothing_to_restore", "excluded": excluded}
    plan = RollbackPlan(operation=ROLLBACK_OPERATIONS[provider], binding=receipt.binding,
                        original_approval_sha256=receipt.approval_sha256, posts=posts)
    return {"status": "approval_required", "approval_sha256": digest(plan),
            "plan": plan.model_dump(mode="json"), "excluded": excluded}


def apply_tag_rollback(cms: TagAdapter, plan: RollbackPlan, approval: str, restore_tags: RestoreTags) -> dict:
    _verify_rollback_target(cms, plan.binding, [post.post_id for post in plan.posts])
    approved_digest = digest(plan)
    if not approval.isascii() or not hmac.compare_digest(approved_digest, approval):
        raise DeliveryError("The exact rollback plan and approval digest must match.")
    changes = []
    receipt = {"binding": plan.binding.model_dump(mode="json"), "approval_sha256": approved_digest,
               "original_approval_sha256": plan.original_approval_sha256, "posts": changes}
    try:
        for post in plan.posts:
            _restore_state(cms, post)
        for post in plan.posts:
            current = _restore_state(cms, post)
            entry = {"post_id": post.post_id, "status": "already_restored"}
            changes.append(entry)
            if current is None:
                continue
            entry["status"] = "write_attempted"
            restore_tags(post.post_id, current, post.restore_tags)
            verified = cms.post(post.post_id)
            if (verified.resolved_locale != post.expected.resolved_locale
                    or not _same_tags(cms.binding.provider, verified.tags, post.restore_tags)):
                raise DeliveryError(f"Verification disagreed with the rollback for post {post.post_id}.")
            entry["status"] = "restored"
    except DeliveryError as exc:
        return {"status": "stopped", "message": str(exc), **receipt}
    return {"status": "complete", **receipt}


def add_plan_arguments(parser: argparse.ArgumentParser, *, rollback: bool = False) -> None:
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--preview", type=Path, help="File with the proposed post tag assignments.")
    action.add_argument("--apply", type=Path, help="File with the exact reviewed plan object.")
    if rollback:
        action.add_argument("--rollback-preview", type=Path, help="File with the original apply receipt.")
        action.add_argument("--rollback", type=Path, help="File with the exact reviewed rollback plan.")
    parser.add_argument("--approve", help="Exact preview SHA-256. Required for applying a plan.")


def run_plan_args(parser: argparse.ArgumentParser, args: argparse.Namespace, cms: TagAdapter,
                  *, restore_tags: RestoreTags | None = None) -> None:
    try:
        if args.preview:
            records = json.loads(args.preview.read_text(encoding="utf-8"))
            if not isinstance(records, list):
                raise DeliveryError("Supply a JSON list of tag assignments.")
            result = preview(cms, [TagAssignment.model_validate(record) for record in records])
        elif getattr(args, "rollback_preview", None):
            receipt = CMSApplyReceipt.model_validate_json(args.rollback_preview.read_text(encoding="utf-8"))
            result = preview_tag_rollback(cms, receipt)
        else:
            if not args.approve:
                raise DeliveryError("Applying a plan requires its exact approval SHA-256.")
            if args.apply:
                result = apply(cms, CMSPlan.model_validate_json(args.apply.read_text(encoding="utf-8")), args.approve)
            elif restore_tags is not None:
                plan = RollbackPlan.model_validate_json(args.rollback.read_text(encoding="utf-8"))
                result = apply_tag_rollback(cms, plan, args.approve, restore_tags)
            else:
                raise DeliveryError("This CMS adapter cannot restore tags.")
    except DeliveryError as exc:
        parser.error(str(exc))
    except (OSError, ValueError, ValidationError, RecursionError):
        parser.error("Check the local plan file and its fields.")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] == "stopped":
        raise SystemExit(1)
