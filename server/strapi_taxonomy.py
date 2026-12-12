"""Preview, connect or restore reviewed tags on a Strapi 5 draft."""

import argparse
import os
import re

import httpx
from pydantic import HttpUrl

from server.cms_taxonomy import Baseline, CMSBinding, TagSpec, add_plan_arguments, cms_json, run_plan_args
from server.delivery_core import DeliveryError


DOCUMENT_ID = re.compile(r"[A-Za-z0-9]{24}")
COLLECTION = re.compile(r"[a-z][a-z0-9-]{0,79}")
FIELD = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,79}")
LOCALE = re.compile(r"[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{2,8}){0,3}")
RESERVED_FIELDS = {"id", "documentId", "updatedAt", "createdAt", "publishedAt", "locale"}


class Strapi:
    def __init__(self, client: httpx.Client, site: HttpUrl, token: str, *, posts: str, tags: str,
                 relation: str, name_field: str = "name", slug_field: str = "slug",
                 locale: str | None = None, tag_locale: str | None = None):
        fields = {relation, name_field, slug_field}
        if (
            not token or not token.isascii() or any(char.isspace() or ord(char) < 33 for char in token)
            or posts == tags or not all(COLLECTION.fullmatch(part) for part in (posts, tags))
            or not all(FIELD.fullmatch(field) for field in fields) or fields & RESERVED_FIELDS
            or name_field == slug_field
            or any(value is not None and not LOCALE.fullmatch(value) for value in (locale, tag_locale))
        ):
            raise ValueError("Check the Strapi API token and taxonomy schema configuration.")
        target = {"posts": posts, "tags": tags, "relation": relation, "tag_name": name_field,
                  "tag_slug": slug_field, "status": "draft"}
        if locale:
            target["locale"] = locale
        if tag_locale:
            target["tag_locale"] = tag_locale
        self.binding = CMSBinding(provider="strapi", site=site, target=target)
        self.api = str(site).rstrip("/") + "/api"
        self.client = client
        self.headers = {"Authorization": f"Bearer {token}"}
        self.posts, self.tags = posts, tags
        self.relation, self.name_field, self.slug_field = relation, name_field, slug_field
        self.locale, self.tag_locale = locale, tag_locale

    def _call(self, method: str, endpoint: str, *, locale: str | None, params=None, body=None):
        query = {**(params or {}), "status": "draft"}
        if locale:
            query["locale"] = locale
        response = cms_json(self.client, method, self.api + "/" + endpoint, service="Strapi",
                            headers=self.headers, params=query, body=body)
        if not isinstance(response, dict) or response.get("error") or "data" not in response:
            raise DeliveryError("Strapi returned unexpected collection data.")
        return response["data"]

    @staticmethod
    def _post_id(value: str) -> str:
        if not DOCUMENT_ID.fullmatch(value):
            raise DeliveryError("Supply a Strapi 5 documentId.")
        return value

    @classmethod
    def _tag_ref(cls, item: dict) -> str:
        doc = cls._post_id(item["documentId"])
        locale = item.get("locale")
        if locale is None:
            return doc
        if not isinstance(locale, str) or not LOCALE.fullmatch(locale):
            raise DeliveryError("Strapi returned an invalid tag locale.")
        return f"{doc}@{locale}"

    def post(self, post_id: str) -> Baseline:
        item = self._call("GET", f"{self.posts}/{self._post_id(post_id)}", locale=self.locale,
                          params={"populate[0]": self.relation})
        try:
            locale = item.get("locale")
            if (item["documentId"] != post_id or not item["updatedAt"] or item["publishedAt"] is not None
                    or (locale is not None and (not isinstance(locale, str) or not LOCALE.fullmatch(locale)))
                    or (self.locale and locale != self.locale)):
                raise ValueError("Wrong document or context.")
            tags = [self._tag_ref(tag) for tag in item[self.relation]]
            return Baseline(tags=tags, revision=item["updatedAt"], resolved_locale=locale if self.locale is None else None)
        except (KeyError, TypeError, ValueError) as exc:
            raise DeliveryError(f"Strapi returned unexpected relation fields for document {post_id}.") from exc

    def _matched_tag(self, item, tag: TagSpec) -> str:
        try:
            if (
                item[self.name_field] == tag.name and item[self.slug_field] == tag.slug
                and item.get("publishedAt") is None and (self.tag_locale is None or item.get("locale") == self.tag_locale)
            ):
                return self._tag_ref(item)
        except (KeyError, TypeError, ValueError):
            pass
        raise DeliveryError(f"Strapi returned a tag that does not match {tag.slug}.")

    def lookup_tag(self, spec: TagSpec) -> str | None:
        items = self._call("GET", self.tags, locale=self.tag_locale,
                           params={f"filters[{self.slug_field}][$eq]": spec.slug, "pagination[pageSize]": "2"})
        if not isinstance(items, list) or len(items) > 1:
            raise DeliveryError(f"Strapi tag lookup was ambiguous for {spec.slug}.")
        return self._matched_tag(items[0], spec) if items else None

    def create_tag(self, spec: TagSpec) -> str:
        data = self._call("POST", self.tags, locale=self.tag_locale,
                          body={"data": {self.name_field: spec.name, self.slug_field: spec.slug}})
        return self._matched_tag(data, spec)

    def write(self, post_id: str, before: Baseline, tags: list[str]) -> None:
        additions = [tag for tag in tags if tag not in before.tags]
        self._change_relations(post_id, before, "connect", additions)

    def restore(self, post_id: str, current: Baseline, original: list[str]) -> None:
        removals = [tag for tag in current.tags if tag not in original]
        self._change_relations(post_id, current, "disconnect", removals)

    def _change_relations(self, post_id: str, before: Baseline, operation: str, tags: list[str]) -> None:
        relations = []
        for tag in tags:
            document, separator, locale = tag.partition("@")
            relation = {"documentId": self._post_id(document)}
            if separator:
                if not LOCALE.fullmatch(locale):
                    raise DeliveryError("Use an exact locale for each localized Strapi tag.")
                relation["locale"] = locale
            relations.append(relation)
        locale = self.locale or before.resolved_locale
        item = self._call("PUT", f"{self.posts}/{self._post_id(post_id)}", locale=locale,
                          body={"data": {self.relation: {operation: relations}}})
        if (not isinstance(item, dict) or item.get("documentId") != post_id
                or "publishedAt" not in item or item["publishedAt"] is not None
                or (locale and item.get("locale") != locale)):
            raise DeliveryError(f"Strapi did not confirm the draft relation update for document {post_id}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", required=True, help="Confirmed HTTPS Strapi base URL.")
    parser.add_argument("--posts", required=True, help="Plural collection API ID for posts.")
    parser.add_argument("--tags", required=True, help="Plural collection API ID for tags.")
    parser.add_argument("--relation", default="tags", help="Post's many-to-many tag relation field.")
    parser.add_argument("--name-field", default="name")
    parser.add_argument("--slug-field", default="slug")
    parser.add_argument("--locale", help="Post locale when localized.")
    parser.add_argument("--tag-locale", help="Tag locale when localized.")
    add_plan_arguments(parser, rollback=True)
    args = parser.parse_args()
    with httpx.Client(trust_env=False) as client:
        try:
            cms = Strapi(client, HttpUrl(args.site), os.environ.get("BLOG_STRAPI_API_TOKEN", ""),
                         posts=args.posts, tags=args.tags, relation=args.relation, name_field=args.name_field,
                         slug_field=args.slug_field, locale=args.locale, tag_locale=args.tag_locale)
        except ValueError:
            parser.error("Check the Strapi site, collection settings and private BLOG_STRAPI_API_TOKEN.")
        run_plan_args(parser, args, cms, restore_tags=cms.restore)


if __name__ == "__main__":
    main()
