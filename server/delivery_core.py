"""Local verified delivery using the upstream blog renderer and preflight checks."""

from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
from typing import Annotated
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from scripts import analyze_blog, blog_preflight as preflight, blog_render
from server.process_env import delivery_environment, prepare_python_command
from server.review_process import REVIEW_CALL_LIMIT_EXIT, REVIEW_CALL_LIMIT_MARKER, ReviewOutputLimit, run_reviewer


MAX_MARKDOWN = 256 * 1024
MAX_HERO = 5 * 1024 * 1024
MAX_BUNDLE_INPUT = 24 * 1024 * 1024
PREVIEWS = ("mobile-375.png", "tablet-768.png", "desktop-1280.png", "desktop-1280-dark.png")
RUBRIC = Path(__file__).resolve().parents[1] / "skills/blog/references/quality-scoring.md"
RUBRIC_VERSION = "upstream-2.4.0"
HEX_DIGEST = r"^[0-9a-f]{64}$"


class DeliveryError(ValueError):
    """A delivery error safe to show to the local client."""


class ReviewAllowanceUnavailable(DeliveryError):
    """The reviewer could not run within its configured call allowance."""


class DeliveryInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    slug: Annotated[str, Field(max_length=96, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")]
    markdown: Annotated[str, Field(min_length=1, max_length=MAX_MARKDOWN)]
    hero_base64: Annotated[str, Field(min_length=1, max_length=4 * ((MAX_HERO + 2) // 3))]
    hero_credit: Annotated[str, Field(min_length=1, max_length=1000)]
    hero_license: Annotated[str, Field(min_length=1, max_length=240)]


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision_sha256: Annotated[str, Field(pattern=HEX_DIGEST)]
    content: Annotated[int, Field(ge=0, le=30)]
    seo: Annotated[int, Field(ge=0, le=25)]
    trust: Annotated[int, Field(ge=0, le=15)]
    technical: Annotated[int, Field(ge=0, le=15)]
    citation_readiness: Annotated[int, Field(ge=0, le=15)]
    p0: Annotated[list[Annotated[str, Field(min_length=1, max_length=300)]], Field(max_length=20)]
    notes: Annotated[str, Field(min_length=1, max_length=4000)]

    @property
    def score(self) -> int:
        return self.content + self.seo + self.trust + self.technical + self.citation_readiness


class ReviewBaseline(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision_sha256: Annotated[str, Field(pattern=HEX_DIGEST)]
    rubric_version: str
    score: Annotated[int, Field(ge=90, le=100)]

    @classmethod
    def from_verified(cls, report: dict) -> ReviewBaseline | None:
        review = report.get("review")
        if report.get("status") != "verified" or not isinstance(review, dict):
            return None
        if review.get("rubric_version") != RUBRIC_VERSION or review.get("revision_sha256") != report.get("revision_sha256"):
            return None
        try:
            verdict = Review.model_validate({name: review.get(name) for name in Review.model_fields})
        except ValueError:
            return None
        if verdict.p0 or verdict.score < 90 or verdict.score != review.get("score"):
            return None
        return cls(revision_sha256=verdict.revision_sha256, rubric_version=RUBRIC_VERSION, score=verdict.score)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")


def hero_bytes(encoded: str) -> tuple[str, bytes]:
    data = base64.b64decode(encoded, validate=True)
    if len(data) > MAX_HERO:
        raise DeliveryError("Hero exceeds 5 MiB.")
    with Image.open(io.BytesIO(data)) as image:
        name = {"PNG": "hero.png", "JPEG": "hero.jpg", "WEBP": "hero.webp"}.get(image.format)
        if not name or image.width < 1200 or image.height < 630 or image.width * image.height > 16_000_000:
            raise DeliveryError("Provide a PNG, JPEG, or WebP hero at least 1200×630 and at most 16 megapixels.")
        image.verify()
    return name, data


def review_bundle(
    command: tuple[str, ...], revision: str, files: dict[str, bytes], timeout: int,
) -> Review:
    evidence = {
        "revision_sha256": revision,
        "rubric_version": RUBRIC_VERSION,
        "rubric": RUBRIC.read_text(encoding="utf-8"),
        "verdict_schema": Review.model_json_schema(),
        "files": {path: base64.b64encode(data).decode("ascii") for path, data in files.items()},
    }
    # The operator chooses the executable. Requests supply data through stdin only.
    environment = delivery_environment()
    executable = prepare_python_command(list(command), environment)
    try:
        exit_code, output = run_reviewer(executable, json_bytes(evidence), environment, timeout)
    except ReviewOutputLimit as exc:
        raise DeliveryError(str(exc)) from exc
    if exit_code == REVIEW_CALL_LIMIT_EXIT and output == REVIEW_CALL_LIMIT_MARKER:
        raise ReviewAllowanceUnavailable("OpenAI review reached its daily call allowance. Check the review budget and UTC reset.")
    if exit_code:
        raise DeliveryError("Reviewer process failed.")
    verdict = Review.model_validate_json(output)
    if verdict.revision_sha256 != revision:
        raise DeliveryError("Review belongs to a different artifact revision.")
    return verdict


def gate(number: int, name: str, *problems: str) -> dict:
    return {"gate": number, "name": name, "passed": not problems, "violations": list(problems), "warnings": []}


def snapshot(folder: Path, input_names: tuple[str, ...]) -> dict[str, bytes]:
    files = {}
    remaining = MAX_BUNDLE_INPUT
    for name in input_names:
        with (folder / name).open("rb") as source:
            data = source.read(remaining + 1)
        if not data or len(data) > remaining:
            raise DeliveryError("Delivery is missing an artifact or exceeds the size limit.")
        files[name] = data
        remaining -= len(data)
    return files


def analyze(markdown: str) -> dict:
    data = markdown.encode("utf-8")
    if not data or len(data) > MAX_MARKDOWN:
        raise DeliveryError("Provide Markdown of at most 256 KiB.")
    with tempfile.TemporaryDirectory(prefix="blog-analysis-") as temporary:
        draft = Path(temporary) / "draft.md"
        draft.write_bytes(data)
        result = analyze_blog.analyze_file(str(draft))
        if "error" in result:
            raise DeliveryError("Could not analyze the supplied Markdown.")
        result["file"] = draft.name
        result["revision_sha256"] = sha256(data)
        return result


def deliver(
    request: DeliveryInput, reviewer: tuple[str, ...], *, review_timeout: int = 120,
    baseline: ReviewBaseline | None = None,
) -> tuple[dict, bytes | None]:
    results: list[dict] = []
    report = {"schema_version": 1, "status": "blocked", "gates": results}
    stage = 1
    try:
        source = request.markdown.encode("utf-8")
        if len(source) > MAX_MARKDOWN or not request.hero_credit.strip() or not request.hero_license.strip():
            raise DeliveryError("Provide Markdown up to 256 KiB and nonempty hero credit and license.")
        if not reviewer or not shutil.which(reviewer[0]):
            raise DeliveryError("Configure an available operator-managed reviewer executable.")
        if not preflight._has_module("patchright") and not preflight._has_module("playwright"):
            raise DeliveryError("Install Patchright or Playwright and its matching Chromium.")
        hero_name, hero = hero_bytes(request.hero_base64)
        results.append(gate(1, "Capability discovery"))

        with tempfile.TemporaryDirectory(prefix="blog-delivery-") as temporary:
            folder = Path(temporary)
            md_name = f"{request.slug}.md"
            html_name = f"{request.slug}.html"
            pdf_name = f"{request.slug}.pdf"
            (folder / md_name).write_bytes(source)
            (folder / hero_name).write_bytes(hero)
            attribution = {"credit": request.hero_credit.strip(), "license": request.hero_license.strip(),
                           "provenance": "supplied by submitter"}
            (folder / "hero-credit.json").write_bytes(json_bytes(attribution))

            stage = 2
            blog_render._render_html(folder / md_name, folder, hero_name)
            if not blog_render._render_pdf(folder / html_name, folder / pdf_name, "playwright"):
                raise DeliveryError("Chromium did not generate a PDF.")
            results.append(preflight.gate_2_format_completeness(folder, request.slug))
            if not results[-1]["passed"]:
                return report, None

            stage = 3
            visual = preflight.gate_3_visual_verification(folder, request.slug)
            results.append(visual)
            if not visual["passed"]:
                return report, None
            names = (md_name, html_name, pdf_name, hero_name, "hero-credit.json",
                     *(f"preview/{name}" for name in PREVIEWS))
            # Limit and freeze everything that will ship, including visual evidence.
            files = snapshot(folder, names)
            hashes = {name: sha256(data) for name, data in files.items()}
            revision = sha256(json_bytes(hashes))
            report["revision_sha256"] = revision
            report["files"] = hashes

            stage = 4
            verdict = review_bundle(reviewer, revision, files, review_timeout)
            report["review"] = {**verdict.model_dump(), "score": verdict.score, "rubric_version": RUBRIC_VERSION}
            problems = []
            if verdict.score < 90:
                problems.append("Independent review score is below 90.")
            if verdict.p0:
                problems.append("Independent review found P0 issues.")
            if baseline is not None:
                comparison = "passed"
                if baseline.rubric_version != RUBRIC_VERSION:
                    comparison = "incomparable"
                    problems.append("The original review uses a different rubric version.")
                elif verdict.score < baseline.score:
                    comparison = "regressed"
                    problems.append(f"Rewrite review score {verdict.score}/100 is below the original {baseline.score}/100.")
                report["rewrite_review"] = {"baseline": baseline.model_dump(), "rewrite_score": verdict.score,
                                            "status": comparison}
            if snapshot(folder, names) != files:
                problems.append("Artifacts changed after the review snapshot was created.")
            results.append(gate(4, "Content review", *problems))
            if problems:
                return report, None

            stage = 5
            results.append(preflight.gate_5_asset_link_integrity(
                folder, request.slug, rendered_schema_validation=preflight._rendered_jsonld_handoff(visual),
            ))
            if not results[-1]["passed"]:
                return report, None
            if snapshot(folder, names) != files:
                results[-1] = gate(5, "Asset and link integrity", "Artifacts changed during verification.")
                return report, None

        report["status"] = "verified"
        archive = io.BytesIO()
        with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
            for name, data in files.items():
                bundle.writestr(name, data)
            bundle.writestr("delivery-report.json", json_bytes(report))
            bundle.writestr("review.json", json_bytes(report["review"]))
        return report, archive.getvalue()
    except Exception as exc:
        problems = {
            1: "Capability or input check failed.",
            2: "Rendering or format verification failed.",
            3: "Visual verification or artifact capture failed.",
            4: "Reviewer timed out or returned an invalid verdict for the current revision.",
            5: "Asset verification or packaging failed.",
        }
        # Exceptions from upstream tools can reveal filesystem paths.
        message = str(exc) if isinstance(exc, DeliveryError) else problems[stage]
        if isinstance(exc, ReviewAllowanceUnavailable):
            report.update(status="interrupted", code="review_daily_call_limit")
        else:
            report["status"] = "blocked"
        failure = gate(stage, "Delivery check", message)
        if results and results[-1]["gate"] == stage:
            results[-1] = failure
        else:
            results.append(failure)
        return report, None
