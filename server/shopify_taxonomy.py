"""Preview, append or restore reviewed tags on a Shopify blog article."""

import argparse
import os
import re

import httpx
from pydantic import HttpUrl

from server.cms_taxonomy import Baseline, CMSBinding, TagSpec, add_plan_arguments, cms_json, run_plan_args
from server.delivery_core import DeliveryError


ARTICLE_ID = re.compile(r"gid://shopify/Article/[1-9][0-9]{0,19}")
READ_ARTICLE = "query ArticleTags($id: ID!) { article(id: $id) { id tags updatedAt } }"
ADD_ARTICLE_TAGS = (
    "mutation AddArticleTags($id: ID!, $tags: [String!]!) { "
    "tagsAdd(id: $id, tags: $tags) { node { id } userErrors { field } } }"
)
REMOVE_ARTICLE_TAGS = (
    "mutation RemoveArticleTags($id: ID!, $tags: [String!]!) { "
    "tagsRemove(id: $id, tags: $tags) { node { id } userErrors { field } } }"
)


class Shopify:
    def __init__(self, client: httpx.Client, site: HttpUrl, token: str, version: str = "2026-10"):
        self.binding = CMSBinding(provider="shopify", site=site, target={"api_version": version})
        if (not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.myshopify\.com", site.host)
                or site.path != "/" or site.port != 443 or not re.fullmatch(r"20[0-9]{2}-(01|04|07|10)", version)
                or not re.fullmatch(r"[A-Za-z0-9_-]{16,256}", token)):
            raise ValueError("Use the primary Shopify domain, a stable API version and a private Admin API token.")
        self.api = f"{str(site).rstrip('/')}/admin/api/{version}/graphql.json"
        self.client = client
        self.token = token

    def _graphql(self, query: str, variables: dict) -> dict:
        payload = cms_json(self.client, "POST", self.api, service="Shopify",
                           headers={"X-Shopify-Access-Token": self.token},
                           body={"query": query, "variables": variables})
        if not isinstance(payload, dict) or payload.get("errors") or not isinstance(data := payload.get("data"), dict):
            raise DeliveryError("Shopify rejected the article tag request. Verify account access and API quota.")
        return data

    def post(self, post_id: str) -> Baseline:
        if not ARTICLE_ID.fullmatch(post_id):
            raise DeliveryError("Supply a Shopify Article global ID.")
        result = self._graphql(READ_ARTICLE, {"id": post_id}).get("article")
        try:
            if result["id"] != post_id:
                raise ValueError("Unexpected article ID.")
            tags = sorted(result["tags"], key=str.casefold)
            return Baseline(tags=tags, revision=result["updatedAt"])
        except (KeyError, TypeError, ValueError) as exc:
            raise DeliveryError(f"Shopify returned unexpected taxonomy fields for article {post_id}.") from exc

    def lookup_tag(self, spec: TagSpec) -> str:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,239}", spec.name):
            raise DeliveryError("Shopify tag additions use letters, numbers and hyphens.")
        # Article tags are strings. No separately managed term needs creation.
        return spec.name

    create_tag = lookup_tag

    def write(self, post_id: str, before: Baseline, tags: list[str]) -> None:
        if len(tags) > 250:
            raise DeliveryError("The approved additions would exceed Shopify's article tag limit.")
        existing = {tag.casefold() for tag in before.tags}
        additions = [tag for tag in tags if tag.casefold() not in existing]
        self._change_tags(post_id, additions, ADD_ARTICLE_TAGS, "tagsAdd")

    def restore(self, post_id: str, current: Baseline, original: list[str]) -> None:
        keep = {tag.casefold() for tag in original}
        removals = [tag for tag in current.tags if tag.casefold() not in keep]
        self._change_tags(post_id, removals, REMOVE_ARTICLE_TAGS, "tagsRemove")

    def _change_tags(self, post_id: str, tags: list[str], query: str, operation: str) -> None:
        result = self._graphql(query, {"id": post_id, "tags": tags}).get(operation)
        if (not isinstance(result, dict) or result.get("userErrors") != []
                or not isinstance(node := result.get("node"), dict) or node.get("id") != post_id):
            raise DeliveryError(f"Shopify did not confirm {operation} for article {post_id}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", required=True, help="Confirmed HTTPS myshopify.com base URL.")
    parser.add_argument("--api-version", default="2026-10")
    add_plan_arguments(parser, rollback=True)
    args = parser.parse_args()
    with httpx.Client(trust_env=False) as client:
        try:
            cms = Shopify(client, HttpUrl(args.site), os.environ.get("BLOG_SHOPIFY_ADMIN_TOKEN", ""), args.api_version)
        except ValueError:
            parser.error("Check the myshopify.com URL, API version and private BLOG_SHOPIFY_ADMIN_TOKEN.")
        run_plan_args(parser, args, cms, restore_tags=cms.restore)


if __name__ == "__main__":
    main()
