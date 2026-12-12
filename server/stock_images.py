"""Search credited stock-photo sources through their official APIs."""

from contextlib import closing
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from threading import Lock
import time
from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, ValidationError

from server.cms_taxonomy import cms_json
from server.delivery_core import DeliveryError
from server.openverse_images import ImageSearch


StockProvider = Literal["unsplash", "pexels", "pixabay"]
PhotoID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
Dimension = Annotated[int, Field(ge=1, le=100_000)]
UNSPLASH_API = "https://api.unsplash.com"
PEXELS_SEARCH = "https://api.pexels.com/v1/search"
PIXABAY_SEARCH = "https://pixabay.com/api/"
PIXABAY_TTL = 24 * 3600
PIXABAY_CACHE_CAP = 256
LICENSES = {
    "unsplash": ("Unsplash License", "https://unsplash.com/license"),
    "pexels": ("Pexels License", "https://www.pexels.com/license/"),
    "pixabay": ("Pixabay Content License", "https://pixabay.com/service/license-summary/"),
}
SOURCE_HOSTS = {"unsplash": {"unsplash.com", "www.unsplash.com"},
                "pexels": {"pexels.com", "www.pexels.com"},
                "pixabay": {"pixabay.com", "www.pixabay.com"}}


class StockSearch(ImageSearch):
    provider: StockProvider


class UnsplashUse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    photo_id: PhotoID
    confirm_photo_use: Literal[True]


class UnsplashLinks(BaseModel):
    html: HttpUrl
    download_location: HttpUrl | None = None


class UnsplashProfile(BaseModel):
    name: Name
    links: UnsplashLinks


class UnsplashURLs(BaseModel):
    regular: HttpUrl


class UnsplashPhoto(BaseModel):
    id: PhotoID
    width: Dimension
    height: Dimension
    description: Annotated[str, Field(max_length=1000)] | None = None
    alt_description: Annotated[str, Field(max_length=1000)] | None = None
    premium: bool = False
    plus: bool = False
    links: UnsplashLinks
    urls: UnsplashURLs
    user: UnsplashProfile


class PexelsPhoto(BaseModel):
    id: Annotated[int, Field(ge=1)]
    width: Dimension
    height: Dimension
    url: HttpUrl
    photographer: Name
    photographer_url: HttpUrl | None = None
    alt: Annotated[str, Field(max_length=1000)] | None = None


class PixabayPhoto(BaseModel):
    id: Annotated[int, Field(ge=1)]
    imageWidth: Dimension
    imageHeight: Dimension
    pageURL: HttpUrl
    user: Name
    tags: Annotated[str, Field(max_length=1000)] | None = None


def provider_url(url: HttpUrl, hosts: set[str]) -> bool:
    return (url.scheme == "https" and url.host in hosts and url.port == 443
            and url.username is None and url.password is None and url.fragment is None)


def unsplash_credit(url: HttpUrl, app_name: str) -> str:
    parts = urlsplit(str(url))
    query = [(key, value) for key, value in parse_qsl(parts.query) if key not in {"utm_source", "utm_medium"}]
    query.extend((("utm_source", app_name), ("utm_medium", "referral")))
    return urlunsplit(parts._replace(query=urlencode(query)))


def candidate(provider: StockProvider, photo_id: str, *, creator: str, page: str, width: int, height: int,
              description: str | None, creator_page: str | None = None) -> dict:
    license_name, license_url = LICENSES[provider]
    return {"id": photo_id, "creator": creator, "creator_page": creator_page, "source_page": page,
            "catalogue_description": description, "credit": f"Photo by {creator} on {provider.title()}",
            "license": license_name, "license_url": license_url, "indexed_dimensions": {"width": width, "height": height}}


def unsplash_candidate(photo: UnsplashPhoto, app_name: str) -> dict | None:
    hosts = SOURCE_HOSTS["unsplash"]
    if (photo.premium or photo.plus or not provider_url(photo.links.html, hosts)
            or not provider_url(photo.user.links.html, hosts)
            or not (photo.links.html.path or "").startswith("/photos/")
            or not (photo.user.links.html.path or "").startswith("/@")
            or not provider_url(photo.urls.regular, {"images.unsplash.com"})):
        return None
    return candidate("unsplash", photo.id, creator=photo.user.name, page=unsplash_credit(photo.links.html, app_name),
                     width=photo.width, height=photo.height, description=photo.description or photo.alt_description,
                     creator_page=unsplash_credit(photo.user.links.html, app_name)) | {
                         "display_image_url": str(photo.urls.regular), "selection_tracking_required": True,
                     }


def pexels_candidate(photo: PexelsPhoto) -> dict | None:
    hosts = SOURCE_HOSTS["pexels"]
    if not provider_url(photo.url, hosts) or not (photo.url.path or "").startswith("/photo/"):
        return None
    profile = str(photo.photographer_url) if photo.photographer_url and provider_url(photo.photographer_url, hosts) else None
    return candidate("pexels", str(photo.id), creator=photo.photographer, page=str(photo.url), width=photo.width,
                     height=photo.height, description=photo.alt, creator_page=profile)


def pixabay_candidate(photo: PixabayPhoto) -> dict | None:
    if not provider_url(photo.pageURL, SOURCE_HOSTS["pixabay"]) or not (photo.pageURL.path or "").startswith("/photos/"):
        return None
    return candidate("pixabay", str(photo.id), creator=photo.user, page=str(photo.pageURL), width=photo.imageWidth,
                     height=photo.imageHeight, description=None) | {"catalogue_tags": photo.tags}


def find_candidates(client: httpx.Client, request: StockSearch, api_key: str, app_name: str | None = None) -> list[dict]:
    provider = request.provider
    limit = request.limit
    if provider == "unsplash":
        if not app_name:
            raise DeliveryError("Configure the Unsplash application name for attribution links.")
        response = cms_json(client, "GET", f"{UNSPLASH_API}/search/photos", service="Unsplash",
                            headers={"Authorization": f"Client-ID {api_key}"}, params={
                                "query": request.query, "per_page": limit, "orientation": "landscape", "content_filter": "high",
                            })
        rows, model = "results", UnsplashPhoto
        convert = partial(unsplash_candidate, app_name=app_name)
    elif provider == "pexels":
        response = cms_json(client, "GET", PEXELS_SEARCH, service="Pexels", headers={"Authorization": api_key},
                            params={"query": request.query, "per_page": limit, "orientation": "landscape"})
        rows, model, convert = "photos", PexelsPhoto, pexels_candidate
    else:
        limit = max(3, limit)
        response = cms_json(client, "GET", PIXABAY_SEARCH, service="Pixabay", params={
            "key": api_key, "q": request.query, "per_page": limit, "orientation": "horizontal",
            "image_type": "photo", "safesearch": "true",
        })
        rows, model, convert = "hits", PixabayPhoto, pixabay_candidate
    if not isinstance(response, dict) or not isinstance(items := response.get(rows), list):
        raise DeliveryError(f"{provider.title()} returned unexpected image results.")
    candidates = []
    for item in items[:limit]:
        try:
            parsed = convert(model.model_validate(item))
        except ValidationError:
            continue
        if parsed and parsed["indexed_dimensions"]["width"] > parsed["indexed_dimensions"]["height"]:
            candidates.append(parsed)
    return candidates


class PixabayCache:
    def __init__(self, path: Path):
        self.path = path
        self.lock = Lock()

    def search(self, client: httpx.Client, request: StockSearch, api_key: str) -> list[dict]:
        request_identity = json.dumps([api_key, request.query, max(3, request.limit)], ensure_ascii=False)
        key = sha256(request_identity.encode("utf-8")).digest()
        try:
            # Only normalized public metadata is cached in the private state directory.
            with self.lock, closing(sqlite3.connect(self.path)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS pixabay_search (key BLOB PRIMARY KEY, expires REAL, results TEXT)")
                db.execute("BEGIN IMMEDIATE")
                db.execute("DELETE FROM pixabay_search WHERE expires <= ?", (time.time(),))
                cached = db.execute("SELECT results FROM pixabay_search WHERE key = ?", (key,)).fetchone()
                if cached is not None:
                    return json.loads(cached[0])
                if db.execute("SELECT COUNT(*) FROM pixabay_search").fetchone()[0] >= PIXABAY_CACHE_CAP:
                    raise DeliveryError("Pixabay search storage is full. Try again after a cached result expires.")
                candidates = find_candidates(client, request, api_key)
                db.execute("INSERT INTO pixabay_search VALUES (?, ?, ?)", (key, time.time() + PIXABAY_TTL, json.dumps(candidates)))
                return candidates
        except (sqlite3.Error, json.JSONDecodeError) as exc:
            raise DeliveryError("Pixabay search storage is unavailable.") from exc


def record_unsplash_use(client: httpx.Client, request: UnsplashUse, api_key: str, app_name: str) -> dict:
    photo_url = f"{UNSPLASH_API}/photos/{request.photo_id}"
    headers = {"Authorization": f"Client-ID {api_key}"}
    try:
        photo = UnsplashPhoto.model_validate(cms_json(client, "GET", photo_url, service="Unsplash", headers=headers))
    except ValidationError as exc:
        raise DeliveryError("Unsplash did not return usable attribution details for the selected image.") from exc
    selected = unsplash_candidate(photo, app_name)
    download = photo.links.download_location
    if (photo.id != request.photo_id or selected is None or download is None
            or not provider_url(download, {"api.unsplash.com"}) or download.path != f"/photos/{photo.id}/download"):
        raise DeliveryError("Unsplash did not return a valid usage link for that photo.")
    if any(key != "ixid" for key, _ in parse_qsl(download.query or "", keep_blank_values=True)):
        raise DeliveryError("Unsplash returned an unexpected usage link parameter.")
    cms_json(client, "GET", str(download), service="Unsplash usage tracking", headers=headers)
    selected.pop("selection_tracking_required")
    return {"status": "ok", "source": "unsplash", "selection_tracked": True, "candidate": selected}
