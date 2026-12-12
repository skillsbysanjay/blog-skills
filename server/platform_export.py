"""Convert approved Markdown and metadata to offline platform draft artifacts."""

from dataclasses import dataclass
from datetime import date
from html import escape
from io import BytesIO
import json
import re
from typing import Annotated, Any, Literal
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints
import yaml

from scripts.blog_render import _markdown_to_html
from server.delivery_core import DeliveryError, MAX_MARKDOWN, json_bytes, sha256
from server.locale_audit import TranslationGroup, inspect_group, normalize_locale, url_text
from server.translation_parity import FRONTMATTER


Platform = Literal["markdown", "next-mdx", "astro", "hugo", "jekyll", "eleventy", "gatsby", "wordpress", "ghost", "html"]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
DRAFT_FIELDS = {
    "markdown": ("date", "updated", "image"),
    "next-mdx": ("date", "lastUpdated", "coverImage"),
    "astro": ("pubDate", "updatedDate", "heroImage"),
    "hugo": ("date", "lastmod", "images"),
    "jekyll": ("date", "last_modified_at", "image"),
    "eleventy": ("date", "lastUpdated", "coverImage"),
    "gatsby": ("date", "lastUpdated", "featuredImage"),
}
MDX = {"next-mdx", "gatsby"}
MAX_PLATFORM_FILE_BYTES = 2 * 1024 * 1024


class PlatformDraftMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slug: Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=120)]
    title: Label
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)] | None = None
    author: Label | None = None
    published: date | None = None
    modified: date | None = None
    canonical: HttpUrl | None = None
    locale: Annotated[str, Field(min_length=2, max_length=10)] = "en"
    translation_group: TranslationGroup | None = None
    translation_source_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-fA-F]{64}$", to_lower=True)] | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="Approved SHA-256 of the complete original-language Markdown file.",
    )
    json_ld: Annotated[str, Field(min_length=2, max_length=64_000)] | None = None
    tags: list[Label] = Field(default_factory=list, max_length=40)
    categories: list[Label] = Field(default_factory=list, max_length=15)
    hero: Annotated[str, Field(min_length=1, max_length=2048)] | None = None
    hero_alt: Label | None = None


class PlatformDraft(PlatformDraftMetadata):
    model_config = ConfigDict(extra="ignore")
    body: Annotated[str, StringConstraints(min_length=1, max_length=MAX_MARKDOWN)]


@dataclass(frozen=True)
class PlatformAttachmentSource:
    sha256: str
    frontmatter: str | None


def platform_draft_from_attachment(
    source: bytes, metadata: PlatformDraftMetadata, expected_sha256: str | None,
) -> tuple[PlatformDraft, PlatformAttachmentSource]:
    digest = sha256(source)
    if expected_sha256 is not None and digest != expected_sha256:
        raise DeliveryError("The attached draft does not match the approved SHA-256.")
    try:
        body = source.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DeliveryError("Upload the draft as UTF-8 Markdown.") from exc
    original_header = None
    if re.match(r"^---[ \t]*(?:\r?\n|$)", body):
        header = FRONTMATTER.match(body)
        if header is None:
            raise DeliveryError("Close the attached YAML frontmatter with a matching delimiter.")
        original_header = header[1]
        if original_header.strip():
            try:
                parsed = yaml.compose(original_header, Loader=yaml.SafeLoader)
            except (yaml.YAMLError, RecursionError, ValueError) as exc:
                raise DeliveryError("Supply valid YAML frontmatter in the attached draft.") from exc
            if not isinstance(parsed, yaml.MappingNode):
                raise DeliveryError("The attached YAML frontmatter must be a mapping.")
        body = body[header.end():]
    if not body.strip():
        raise DeliveryError("The attached draft contains no Markdown body.")
    return PlatformDraft(**metadata.model_dump(), body=body), PlatformAttachmentSource(digest, original_header)


def _metadata(platform: Platform, draft: PlatformDraft, head_fields: dict[str, Any]) -> dict[str, Any]:
    published, modified, hero = DRAFT_FIELDS[platform]
    fields = {
        "title": draft.title, "description": draft.description, "slug": draft.slug, **head_fields,
        "author": draft.author, "tags": draft.tags or None,
        "categories": draft.categories or None, "draft": True,
        published: draft.published.isoformat() if draft.published else None,
        modified: draft.modified.isoformat() if draft.modified else None,
        hero: ([draft.hero] if platform == "hugo" else draft.hero) if draft.hero else None,
        "imageAlt": draft.hero_alt,
    }
    if platform == "eleventy":
        fields.update(permalink=False, eleventyExcludeFromCollections=True)
    elif platform == "hugo":
        fields["translationKey"] = head_fields.get("translationGroupId")
    return {key: value for key, value in fields.items() if value is not None}


def _encode_json_ld(source: str) -> str:
    try:
        document = json.loads(source)
        encoded = json.dumps(document, allow_nan=False, separators=(",", ":"))
    except (ValueError, RecursionError) as exc:
        raise DeliveryError("Supply valid JSON-LD in the json_ld field.") from exc
    if not isinstance(document, dict) and not (
        isinstance(document, list) and document and all(isinstance(node, dict) for node in document)
    ):
        raise DeliveryError("Supply a JSON-LD object or an array of objects.")
    # Escape HTML parser delimiters when embedding the data in a script element.
    return encoded.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def format_platform(platform: Platform, draft: PlatformDraft) -> dict[str, Any]:
    body = draft.body.replace("\r\n", "\n").strip()
    if not body or body.splitlines()[0].strip() == "---":
        raise DeliveryError("Supply an article body with the metadata in the draft fields.")
    if draft.published and draft.modified and draft.modified < draft.published:
        raise DeliveryError("The modified date cannot precede the publication date.")
    locale = normalize_locale(draft.locale)
    canonical = url_text(draft.canonical)
    json_ld = _encode_json_ld(draft.json_ld) if draft.json_ld is not None else None
    hreflang = {}
    group_fields = {}
    revisions = {}
    notes = []
    if draft.translation_group is not None:
        group = inspect_group(draft.translation_group)
        own_url = group["versions"].get(locale)
        if own_url is None:
            raise DeliveryError("Supply a destination URL for the draft locale in the translation group.")
        if canonical is not None and canonical != own_url:
            raise DeliveryError("The draft canonical must match the translation group's destination for this locale.")
        canonical = own_url
        group_fields = {"translationGroupId": group["group_id"], "sourceLanguage": group["source_locale"]}
        hreflang = {code: url for code, url in group["versions"].items() if url is not None}
        if group["default_url"]:
            hreflang["x-default"] = group["default_url"]
    if draft.translation_source_sha256 is not None:
        if not group_fields or locale == group_fields["sourceLanguage"]:
            raise DeliveryError("Supply a translation source SHA-256 only for a target locale in a translation group.")
        revisions["sourceHash"] = draft.translation_source_sha256
    base = f"{draft.slug}-{platform}"

    if platform in DRAFT_FIELDS:
        if platform in MDX:
            # Restrict this export to text-only Markdown. MDX loaders can run JS.
            if re.search(r"[<{}]|^\s*(?:import|export)\b", body, re.MULTILINE):
                raise DeliveryError("The MDX draft accepts plain Markdown without JSX, braces, or module statements. Export Markdown for the original source.")
            notes.append("Load the YAML header with a frontmatter-aware MDX pipeline. Exclude drafts from production route generation.")
        if platform == "jekyll":
            notes.append("Place the article in the project's _drafts folder for local preview.")
            base = draft.slug
        if platform == "hugo" and group_fields:
            notes.append("Place each variant in its configured Hugo language directory or add the site's language suffix. "
                         "Keep the same translationKey across the variants.")
        markdown_body = f"\n{body}\n"
        if revisions:
            revisions["translationHash"] = sha256(markdown_body.encode("utf-8"))
        head_fields = {"lang": locale, "canonical": canonical, "hreflang": hreflang or None, "json_ld": json_ld,
                       **group_fields, **revisions}
        frontmatter = yaml.safe_dump(_metadata(platform, draft, head_fields), allow_unicode=True, sort_keys=False)
        extension = "mdx" if platform in MDX else "md"
        filename = f"{base}.{extension}"
        content = f"---\n{frontmatter}---\n{markdown_body}"
        notes.append("Review field names and media paths against the target site's template before import.")
    else:
        html = _markdown_to_html(body)
        if platform == "html":
            title = escape(draft.title)
            metadata = ['<meta charset="utf-8">', '<meta name="viewport" content="width=device-width, initial-scale=1">',
                        '<meta name="robots" content="noindex">', f"<title>{title}</title>"]
            if draft.description:
                metadata.append(f'<meta name="description" content="{escape(draft.description, quote=True)}">')
            if canonical:
                metadata.append(f'<link rel="canonical" href="{escape(canonical, quote=True)}">')
            metadata.extend(
                f'<link rel="alternate" hreflang="{code}" href="{escape(url, quote=True)}">'
                for code, url in hreflang.items()
            )
            if json_ld is not None:
                metadata.append(f'<script type="application/ld+json">{json_ld}</script>')
            head = "\n".join(metadata)
            filename = f"{base}.html"
            content = f'<!doctype html>\n<html lang="{locale}">\n<head>\n{head}\n</head>\n<body><main><article>\n{html}\n</article></main></body>\n</html>\n'
        else:
            post = {"title": draft.title, "slug": draft.slug, "status": "draft"}
            if platform == "wordpress":
                post.update(content=html)
                if draft.description:
                    post["excerpt"] = draft.description
                payload = post
                notes.append("Import through the WordPress posts endpoint. Map taxonomy, authors and media to site-specific IDs.")
            else:
                post.update(html=html)
                if draft.description:
                    post["custom_excerpt"] = draft.description
                if canonical:
                    post["canonical_url"] = canonical
                payload = {"posts": [post]}
                notes.append("Import through the Ghost Admin posts endpoint with source=html. Review the converted draft in Ghost.")
            filename = f"{base}.json"
            content = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            notes.append("Apply publication dates, category assignments and featured media in the destination editor.")
    editorial = draft.model_dump(mode="json", exclude={"body", "translation_group", "translation_source_sha256", "json_ld"},
                                 exclude_none=True)
    editorial["locale"] = locale
    editorial.update({**group_fields, **revisions})
    if json_ld is not None:
        editorial["json_ld"] = json_ld
        if platform != "html":
            notes.append("Map the supplied JSON-LD into the destination's structured-data settings or head template.")
    if hreflang:
        editorial.update(canonical=canonical, hreflang=hreflang)
        if platform != "html":
            notes.append("Apply the supplied hreflang map in the destination template or localization settings.")
    return {
        "platform": platform,
        "filename": filename,
        "content": content,
        "editorial_metadata": editorial,
        "review_notes": notes,
    }


def pack_platform_draft(
    platform: Platform, draft: PlatformDraft, source: PlatformAttachmentSource | None = None,
) -> tuple[dict[str, Any], bytes]:
    result = format_platform(platform, draft)
    content = result.pop("content").encode("utf-8")
    if len(content) > MAX_PLATFORM_FILE_BYTES:
        raise DeliveryError("The formatted platform draft exceeds 2 MiB.")
    filename = result["filename"]
    file_digest = sha256(content)
    manifest = {"schema_version": 1, **result, "sha256": file_digest}
    files = [(filename, content)]
    if source is not None:
        manifest["source_sha256"] = source.sha256
        if source.frontmatter is not None:
            manifest["source_frontmatter_file"] = "source-frontmatter.yaml"
            files.append(("source-frontmatter.yaml", source.frontmatter.encode("utf-8")))
    files.append(("draft-export.json", json_bytes(manifest)))
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, data in files:
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    report = {"status": "platform_draft_ready", "job_kind": "platform_draft", "platform": platform,
              "filename": filename, "sha256": file_digest, "review_notes": result["review_notes"]}
    if source is not None:
        report["source_sha256"] = source.sha256
    return report, buffer.getvalue()
