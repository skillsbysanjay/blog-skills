"""Preview, attach or restore reviewed tag references in Sanity Content Lake."""

import argparse
import json
import os
import re

import httpx
from pydantic import HttpUrl

from server.cms_taxonomy import Baseline, CMSBinding, TagSpec, add_plan_arguments, cms_json, run_plan_args
from server.delivery_core import DeliveryError, sha256


DOCUMENT_ID = re.compile(r"[A-Za-z0-9_-][.A-Za-z0-9_-]{0,127}")
FIELD = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,79}")
PROJECT = re.compile(r"[a-z0-9]{5,32}")
DATASET = re.compile(r"[a-z0-9_][a-z0-9_-]{0,63}")
API_VERSION = "v2025-02-19"


class Sanity:
    def __init__(self, client: httpx.Client, project_id: str, dataset: str, token: str, *,
                 post_type: str, tag_type: str, relation: str, name_field: str = "title", slug_field: str = "slug"):
        if (
            not PROJECT.fullmatch(project_id) or not DATASET.fullmatch(dataset)
            or not token or not token.isascii() or any(char.isspace() or ord(char) < 33 for char in token)
            or not all(FIELD.fullmatch(field) for field in (post_type, tag_type, relation, name_field, slug_field))
            or post_type == tag_type or name_field == slug_field
        ):
            raise ValueError("Check the Sanity project, dataset, schema mappings and private API token.")
        site = HttpUrl(f"https://{project_id}.api.sanity.io")
        target = {"dataset": dataset, "post_type": post_type, "tag_type": tag_type, "relation": relation,
                  "name_field": name_field, "slug_field": slug_field, "api_version": API_VERSION}
        self.binding = CMSBinding(provider="sanity", site=site, target=target)
        self.client = client
        self.base_url = f"{str(site).rstrip('/')}/{API_VERSION}/data"
        self.headers = {"Authorization": f"Bearer {token}"}
        self.dataset = dataset
        self.post_type, self.tag_type = post_type, tag_type
        self.relation, self.name_field, self.slug_field = relation, name_field, slug_field

    def _query(self, query: str, **params):
        response = cms_json(self.client, "GET", f"{self.base_url}/query/{self.dataset}", service="Sanity",
                            headers=self.headers, params={"query": query, "perspective": "raw", "returnQuery": "false",
                                                          **{f"${key}": json.dumps(value) for key, value in params.items()}})
        if not isinstance(response, dict) or "result" not in response:
            raise DeliveryError("Sanity returned unexpected content data.")
        return response["result"]

    def _mutate(self, mutation: dict, document_id: str) -> None:
        response = cms_json(self.client, "POST", f"{self.base_url}/mutate/{self.dataset}", service="Sanity",
                            headers=self.headers, params={"visibility": "sync", "returnIds": "true"},
                            body={"mutations": [mutation]})
        results = response.get("results") if isinstance(response, dict) else None
        if (not isinstance(results, list) or len(results) != 1
                or not isinstance(results[0], dict) or results[0].get("id") != document_id):
            raise DeliveryError("Sanity did not confirm the approved mutation.")

    @staticmethod
    def _post_id(value: str) -> str:
        if not DOCUMENT_ID.fullmatch(value) or value.startswith("versions."):
            raise DeliveryError("Supply an exact Sanity document ID or an existing drafts.ID.")
        return value

    def post(self, post_id: str) -> Baseline:
        doc = self._query(f'*[_id == $id && _type == $kind][0]{{_id, _rev, "tags": coalesce({self.relation}, [])}}',
                          id=self._post_id(post_id), kind=self.post_type)
        try:
            tags = [item["_ref"] for item in doc["tags"] if item["_type"] == "reference"]
            if doc["_id"] != post_id or not doc["_rev"] or len(tags) != len(doc["tags"]):
                raise ValueError("Unexpected document or non-reference tag values.")
            return Baseline(tags=tags, revision=doc["_rev"])
        except (KeyError, TypeError, ValueError) as exc:
            raise DeliveryError(f"Sanity returned unexpected taxonomy fields for document {post_id}.") from exc

    def lookup_tag(self, spec: TagSpec) -> str | None:
        query = (
            f'*[_type == $kind && {self.slug_field}.current == $slug && !(_id in path("drafts.**"))'
            f' && !(_id in path("versions.**"))][0...2]{{_id, "label": {self.name_field}}}'
        )
        results = self._query(query, kind=self.tag_type, slug=spec.slug)
        if not isinstance(results, list) or len(results) > 1:
            raise DeliveryError(f"Sanity tag lookup was ambiguous for {spec.slug}.")
        if not results:
            return None
        try:
            tag = results[0]
            if tag["label"] == spec.name and DOCUMENT_ID.fullmatch(tag["_id"]):
                return tag["_id"]
        except (KeyError, TypeError):
            pass
        raise DeliveryError(f"Sanity returned a tag that does not match {spec.slug}.")

    def create_tag(self, spec: TagSpec) -> str:
        stable_id = f"chatgpt-blog-tag-{sha256(f'{self.tag_type}:{spec.slug}'.encode())[:32]}"
        self._mutate({"createIfNotExists": {
            "_id": stable_id, "_type": self.tag_type, self.name_field: spec.name,
            self.slug_field: {"_type": "slug", "current": spec.slug},
        }}, stable_id)
        if self.lookup_tag(spec) != stable_id:
            raise DeliveryError(f"Sanity could not verify the created tag {spec.slug}.")
        return stable_id

    def write(self, post_id: str, before: Baseline, tags: list[str]) -> None:
        refs = [{"_type": "reference", "_ref": tag, "_key": sha256(tag.encode())[:24]}
                for tag in tags if tag not in before.tags]
        self._mutate({"patch": {
            "id": self._post_id(post_id), "ifRevisionID": before.revision,
            "setIfMissing": {self.relation: []},
            "insert": {"after": f"{self.relation}[-1]", "items": refs},
        }}, post_id)

    def restore(self, post_id: str, current: Baseline, original: list[str]) -> None:
        retained = len(original)
        if not current.revision or retained >= len(current.tags) or current.tags[:retained] != original:
            raise DeliveryError("Sanity rollback requires the verified revision and original array prefix.")
        self._mutate({"patch": {
            "id": self._post_id(post_id), "ifRevisionID": current.revision,
            "unset": [f"{self.relation}[{retained}:]"],
        }}, post_id)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--post-type", default="post")
    parser.add_argument("--tag-type", default="tag")
    parser.add_argument("--relation", default="tags")
    parser.add_argument("--name-field", default="title")
    parser.add_argument("--slug-field", default="slug")
    add_plan_arguments(parser, rollback=True)
    args = parser.parse_args()
    with httpx.Client(trust_env=False) as client:
        try:
            cms = Sanity(client, args.project_id, args.dataset, os.environ.get("BLOG_SANITY_API_TOKEN", ""),
                         post_type=args.post_type, tag_type=args.tag_type, relation=args.relation,
                         name_field=args.name_field, slug_field=args.slug_field)
        except ValueError:
            parser.error("Check the Sanity project, dataset, schema settings and private BLOG_SANITY_API_TOKEN.")
        run_plan_args(parser, args, cms, restore_tags=cms.restore)


if __name__ == "__main__":
    main()
