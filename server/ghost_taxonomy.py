"""Preview, apply or restore reviewed Ghost post tags using a private Admin API key."""

import argparse
from html import unescape
import os
import re
import time

import httpx
import jwt
from pydantic import HttpUrl, ValidationError

from server.cms_taxonomy import Baseline, CMSBinding, TagSpec, add_plan_arguments, cms_json, run_plan_args
from server.delivery_core import DeliveryError


GHOST_ID = re.compile(r"[0-9a-f]{24}")


class Ghost:
    def __init__(self, client: httpx.Client, site: HttpUrl, admin_key: str, version: str = "v6.0"):
        if not re.fullmatch(r"[a-f0-9]{24}:[a-f0-9]{64}", admin_key) or not re.fullmatch(r"v[1-9]\d*\.\d+", version):
            raise ValueError("Configure a Ghost Admin API key and a valid API version.")
        self.binding = CMSBinding(provider="ghost", site=site, target={"api_version": version})
        self.api = str(site).rstrip("/") + "/ghost/api/admin"
        self.client = client
        self.key_id, secret = admin_key.split(":")
        self.secret = bytes.fromhex(secret)

    def _call(self, method: str, path: str, *, params=None, body=None):
        now = int(time.time())
        token = jwt.encode({"iat": now, "exp": now + 180, "aud": "/admin/"}, self.secret, algorithm="HS256",
                           headers={"kid": self.key_id})
        return cms_json(self.client, method, self.api + path, service="Ghost", params=params, body=body,
                        headers={"Authorization": f"Ghost {token}", "Accept-Version": self.binding.target["api_version"]})

    def post(self, post_id: str) -> Baseline:
        if not GHOST_ID.fullmatch(post_id):
            raise DeliveryError("Use an exact Ghost post ID.")
        response = self._call("GET", f"/posts/{post_id}/", params={"include": "tags", "fields": "id,updated_at"})
        try:
            item, = response["posts"]
            tags = [tag["id"] for tag in item["tags"]]
            if item["id"] != post_id or not item["updated_at"] or not all(GHOST_ID.fullmatch(tag) for tag in tags):
                raise ValueError("Invalid Ghost post or tag ID.")
            return Baseline(tags=tags, revision=item["updated_at"])
        except (KeyError, TypeError, ValueError) as exc:
            raise DeliveryError(f"Ghost returned unexpected taxonomy fields for post {post_id}.") from exc

    @staticmethod
    def _tag_id(result, spec: TagSpec) -> str:
        try:
            if (GHOST_ID.fullmatch(result["id"]) and result["slug"] == spec.slug
                    and unescape(result["name"]) == spec.name and result.get("visibility", "public") == "public"):
                return result["id"]
        except (KeyError, TypeError, AttributeError):
            pass
        raise DeliveryError(f"Ghost returned a different tag for slug {spec.slug}.")

    def lookup_tag(self, spec: TagSpec) -> str | None:
        result = self._call("GET", "/tags/", params={"filter": f"slug:{spec.slug}", "limit": 2})
        tags = result.get("tags") if isinstance(result, dict) else None
        if not isinstance(tags, list) or len(tags) > 1:
            raise DeliveryError(f"Ghost tag lookup was ambiguous for {spec.slug}.")
        return self._tag_id(tags[0], spec) if tags else None

    def create_tag(self, spec: TagSpec) -> str:
        result = self._call("POST", "/tags/", body={"tags": [{"name": spec.name, "slug": spec.slug}]})
        try:
            tag, = result["tags"]
        except (KeyError, TypeError, ValueError) as exc:
            raise DeliveryError(f"Ghost returned unexpected results when creating tag {spec.slug}.") from exc
        return self._tag_id(tag, spec)

    def write(self, post_id: str, before: Baseline, tags: list[str]) -> None:
        self._call("PUT", f"/posts/{post_id}/", body={"posts": [
            {"updated_at": before.revision, "tags": [{"id": tag} for tag in tags]},
        ]})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", required=True, help="Confirmed HTTPS Ghost Admin base URL.")
    parser.add_argument("--api-version", default="v6.0")
    add_plan_arguments(parser, rollback=True)
    args = parser.parse_args()
    with httpx.Client(trust_env=False) as client:
        try:
            cms = Ghost(client, HttpUrl(args.site), os.environ.get("BLOG_GHOST_ADMIN_KEY", ""), args.api_version)
        except (ValueError, ValidationError):
            parser.error("Check the Ghost site URL, API version and private BLOG_GHOST_ADMIN_KEY.")
        run_plan_args(parser, args, cms, restore_tags=cms.write)


if __name__ == "__main__":
    main()
