"""Find attributable image candidates without retrieving or modifying them."""

from typing import Annotated
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, ValidationError

from server.cms_taxonomy import cms_json
from server.delivery_core import DeliveryError


OPENVERSE_IMAGES = "https://api.openverse.org/v1/images/"
LICENSES = {"by", "by-sa", "cc0", "pdm"}


class ImageSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    limit: Annotated[int, Field(ge=1, le=15)] = 8


class ImageResult(BaseModel):
    id: UUID
    title: Annotated[str, Field(max_length=600)] | None = None
    creator: Annotated[str, Field(max_length=600)] | None = None
    license: str
    license_version: str | None = None
    license_url: HttpUrl
    foreign_landing_url: HttpUrl
    width: Annotated[int, Field(ge=1)] | None = None
    height: Annotated[int, Field(ge=1)] | None = None
    mature: bool = False


def _license_path(license: str, url: HttpUrl) -> bool:
    if url.host not in {"creativecommons.org", "www.creativecommons.org"}:
        return False
    prefix = {"by": "/licenses/by/", "by-sa": "/licenses/by-sa/",
              "cc0": "/publicdomain/zero/", "pdm": "/publicdomain/mark/"}.get(license)
    return prefix is not None and url.path is not None and url.path.startswith(prefix)


def find_openverse_images(client: httpx.Client, search: ImageSearch) -> dict:
    report = cms_json(client, "GET", OPENVERSE_IMAGES, service="Openverse", params={
        "q": search.query, "page_size": str(search.limit), "license": ",".join(sorted(LICENSES)),
        "aspect_ratio": "wide", "size": "large", "mature": "false",
    })
    if not isinstance(report, dict) or not isinstance(rows := report.get("results"), list):
        raise DeliveryError("Openverse returned unexpected image results.")
    candidates = []
    for row in rows[:search.limit]:
        try:
            item = ImageResult.model_validate(row)
        except ValidationError:
            continue
        if (
            item.mature or not _license_path(item.license, item.license_url)
            or item.license in {"by", "by-sa"} and not (item.creator and item.creator.strip())
            or item.foreign_landing_url.username is not None or item.foreign_landing_url.password is not None
        ):
            continue
        dimensions = {"width": item.width, "height": item.height} if item.width and item.height else None
        candidates.append({"id": str(item.id), "title": item.title, "creator": item.creator,
                           "source_page": str(item.foreign_landing_url), "license": item.license,
                           "license_version": item.license_version, "license_url": str(item.license_url),
                           "indexed_dimensions": dimensions})
    return {"status": "ok", "source": "openverse_catalog", "query": search.query,
            "candidates": candidates, "source_review_required": True}
