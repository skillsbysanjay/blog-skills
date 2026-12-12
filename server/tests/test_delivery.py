"""Exercise real rendering and the local HTTP contracts using public fixtures."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
from pathlib import Path
import secrets
import socket
import sys
import subprocess
from threading import Thread
import time
from unittest.mock import Mock, call
from zipfile import ZipFile

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from PIL import Image
import pytest
import uvicorn

from plugins.review_inputs import ARTICLE_SOURCE, HERO_CREDIT, HERO_LICENSE, HERO_SOURCE, REVIEW_SLUG, review_article
from server.delivery_core import DeliveryInput, RUBRIC_VERSION, ReviewBaseline, deliver
from server.delivery_worker import run_worker
from server.job_store import JobStore
from server.mcp_delivery import create_app
from server.review_process import REVIEW_CALL_LIMIT_EXIT, REVIEW_CALL_LIMIT_MARKER
from scripts.blog_preflight import _capture_preview
from scripts.blog_render import _render_pdf_to_path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


@pytest.fixture
def draft() -> DeliveryInput:
    return DeliveryInput(
        slug=REVIEW_SLUG, markdown=review_article((ROOT / ARTICLE_SOURCE).read_bytes()).decode("utf-8"),
        hero_base64=base64.b64encode((ROOT / HERO_SOURCE).read_bytes()).decode("ascii"),
        hero_credit=HERO_CREDIT, hero_license=HERO_LICENSE,
    )


def reviewer(mode: str) -> tuple[str, ...]:
    return sys.executable, str(HERE / "reviewer_fixture.py"), mode


@pytest.mark.parametrize("error_kind", ["protocol", "timeout"])
def test_screenshot_recovers_once_from_capture_error(error_kind, tmp_path):
    from patchright.sync_api import Error, TimeoutError

    first_failure = {
        "protocol": Error("Page.screenshot: Protocol error (Page.captureScreenshot): Unable to capture screenshot"),
        "timeout": TimeoutError("Page.screenshot: Timeout 30000ms exceeded"),
    }[error_kind]
    browser = Mock()
    first, second = Mock(), Mock()
    browser.new_context.side_effect = [first, second]
    first.new_page.return_value.screenshot.side_effect = first_failure
    second.new_page.return_value.screenshot.return_value = b"screenshot"
    viewport = {"width": 1280, "height": 800}
    html_path = tmp_path / "draft.html"

    capture = _capture_preview(browser, html_path, viewport, Error, TimeoutError, dark=True)
    assert capture == (second, second.new_page.return_value, b"screenshot", True)
    assert browser.new_context.call_args_list == [
        call(viewport=viewport, color_scheme="dark", service_workers="block"),
        call(viewport=viewport, color_scheme="dark", service_workers="block"),
    ]
    for context in (first, second):
        assert context.route.called and context.route_web_socket.called
        context.new_page.return_value.goto.assert_called_once_with(
            html_path.as_uri(), wait_until="networkidle", timeout=30_000,
        )
        context.new_page.return_value.screenshot.assert_called_once_with(full_page=True)
    first.close.assert_called_once_with()
    second.close.assert_not_called()


@pytest.mark.parametrize("repeat_capture_failure", [False, True])
def test_screenshot_propagates_terminal_failure(repeat_capture_failure, tmp_path):
    from patchright.sync_api import Error, TimeoutError

    browser = Mock()
    first, second = Mock(), Mock()
    browser.new_context.side_effect = [first, second]
    first_failure = Error("Unable to capture screenshot") if repeat_capture_failure else Error("Page closed")
    second_failure = TimeoutError("Second capture timed out")
    first.new_page.return_value.screenshot.side_effect = first_failure
    second.new_page.return_value.screenshot.side_effect = second_failure

    with pytest.raises(Error) as raised:
        _capture_preview(browser, tmp_path / "draft.html", {"width": 375, "height": 800}, Error, TimeoutError)
    assert raised.value is (second_failure if repeat_capture_failure else first_failure)
    assert browser.new_context.call_count == (2 if repeat_capture_failure else 1)
    first.close.assert_called_once_with()
    assert second.close.call_count == int(repeat_capture_failure)


def test_preview_navigation_failure_closes_context_without_retrying(tmp_path):
    from patchright.sync_api import Error, TimeoutError

    browser = Mock()
    context = browser.new_context.return_value
    context.new_page.return_value.goto.side_effect = TimeoutError("Page.goto: Timeout 30000ms exceeded")
    with pytest.raises(TimeoutError):
        _capture_preview(browser, tmp_path / "draft.html", {"width": 375, "height": 800}, Error, TimeoutError)
    browser.new_context.assert_called_once()
    context.close.assert_called_once_with()
    context.new_page.return_value.screenshot.assert_not_called()


def test_delivery_recaptures_mobile_and_dark_previews_in_fresh_contexts(draft, monkeypatch):
    from patchright.sync_api import Error, Page

    capture = Page.screenshot
    failed_contexts = {}

    def fail_on_first_context(page, *args, **kwargs):
        width = page.viewport_size["width"]
        dark = page.evaluate("() => matchMedia('(prefers-color-scheme: dark)').matches")
        if (width, dark) in {(375, False), (1280, True)}:
            failed = failed_contexts.setdefault((width, dark), page.context)
            if page.context is failed:
                raise Error("Page.screenshot: Protocol error (Page.captureScreenshot): Unable to capture screenshot")
        return capture(page, *args, **kwargs)

    monkeypatch.setattr(Page, "screenshot", fail_on_first_context)
    report, archive = deliver(draft, reviewer("pass"))
    assert report["status"] == "verified", report["gates"]
    assert len(failed_contexts) == 2
    visual = next(gate for gate in report["gates"] if gate["gate"] == 3)
    assert "mobile: screenshot recovered in a fresh browser context" in visual["warnings"]
    assert "desktop-dark: screenshot recovered in a fresh browser context" in visual["warnings"]
    with ZipFile(io.BytesIO(archive)) as bundle:
        previews = [name for name in bundle.namelist() if name.startswith("preview/")]
        assert len(previews) == 4
        for name in previews:
            with Image.open(io.BytesIO(bundle.read(name))) as image:
                image.verify()


def test_review_allowance_interrupts_the_worker_without_spending_a_repair_attempt(draft, tmp_path):
    command = (sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.argv[1].encode()); sys.exit(int(sys.argv[2]))",
               REVIEW_CALL_LIMIT_MARKER.decode("ascii"), str(REVIEW_CALL_LIMIT_EXIT))
    report, archive = run_worker(draft, command, review_timeout=20)
    assert archive is None and report["status"] == "interrupted", report
    assert report["code"] == "review_daily_call_limit"
    assert report["gates"][-1]["gate"] == 4 and not report["gates"][-1]["passed"]
    assert "daily call allowance" in report["gates"][-1]["violations"][0]

    store = JobStore(tmp_path / "jobs.sqlite3")
    store.initialize()
    job_id, token = "a" * 32, "fixture-token"
    assert store.reserve(job_id, token)[0] == "reserved"
    store.finish(job_id, report, time.time() + 60, archive)
    recorded = store.lookup(job_id, token)
    assert recorded is not None and recorded.report["repair"]["failed_attempts"] == 0
    assert recorded.report["repair"]["available"]


def test_english_readability_uses_packaged_corpus_without_a_download(tmp_path):
    code = """
import sys
import nltk

def unexpected_download(*args, **kwargs):
    raise AssertionError('Scoring called the NLTK downloader')

nltk.data.path[:] = [sys.argv[1]]
nltk.download = unexpected_download
from scripts.analyze_blog import analyze_readability
result = analyze_readability('Editorial planning gives an article a clear structure. Read both paragraphs aloud.')
assert result['estimated'] is False, result
assert 'gunning_fog' in result
"""
    subprocess.run([sys.executable, "-c", code, str(tmp_path)], check=True, timeout=25)


def test_loopback_mcp_delivery_and_protected_download(draft, tmp_path, record_property):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    token = secrets.token_urlsafe(32)
    another_token = secrets.token_urlsafe(32)
    inbox = tmp_path / "inbox"
    command = (sys.executable, "-m", "server.human_review", "wait", "--inbox", str(inbox),
               "--wait-seconds", "60")
    app = create_app(command, token, port, tmp_path / "jobs.sqlite3", review_timeout=65,
                     user_tokens={"another-editor": another_token})
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
    thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()

    async def exercise():
        base_url = f"http://127.0.0.1:{port}"
        async with httpx.AsyncClient(trust_env=False, timeout=90) as anonymous:
            assert (await anonymous.post(f"{base_url}/mcp", json={})).status_code == 401
            assert (await anonymous.get(f"{base_url}/metrics")).status_code == 401

        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {token}"}, trust_env=False, timeout=90,
        ) as authenticated:
            async with streamable_http_client(f"{base_url}/mcp", http_client=authenticated) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    assert {tool.name for tool in tools.tools} == {
                        "analyze_draft", "start_delivery", "repair_delivery", "get_delivery", "delete_delivery",
                        "create_download_link", "learn_blog_voice", "schedule_editorial_calendar",
                        "inspect_topic_cluster", "record_cluster_draft", "render_topic_cluster_map",
                        "reconcile_topic_cluster", "pause_topic_cluster", "resume_topic_cluster",
                        "inspect_blog_inventory", "import_blog_sitemap", "inspect_blog_link_snapshots",
                        "compare_search_exports",
                        "summarize_blog_discourse",
                        "inspect_translation_group",
                        "inspect_translation_sitemaps",
                        "inspect_translation_coverage",
                        "check_translation_parity",
                        "inspect_blog_taxonomy",
                        "format_blog_platform_draft", "export_blog_platform_draft",
                        "inspect_analytics_export",
                        "prepare_google_indexing_notification",
                        "inspect_notebook_sources", "find_notebook_evidence",
                        "render_blog_chart",
                        "export_google_performance_report",
                        "view_google_quotas",
                        "prepare_blog_media",
                        "start_delivery_with_media_hero",
                        "repair_delivery_with_media_hero",
                    }
                    audit = await session.call_tool("inspect_blog_inventory", {"inventory": {
                        "origin": "https://example.com",
                        "pages": [{"url": "/", "internal_links": ["/guide"]}, {"url": "/guide"}],
                    }})
                    assert not audit.isError and audit.structuredContent["orphan_candidates"] is None
                    assert audit.structuredContent["incoming_links_from_inventory"]["https://example.com/guide"] == 1
                    imported = await session.call_tool("import_blog_sitemap", {
                        "origin": "https://example.com",
                        "sitemap_xml": "<urlset><url><loc>https://example.com/guide</loc></url></urlset>",
                    })
                    assert not imported.isError and imported.structuredContent["inventory"]["pages"] == [
                        {"url": "https://example.com/guide", "queries": []},
                    ]
                    snapshots = await session.call_tool("inspect_blog_link_snapshots", {
                        "inventory": imported.structuredContent["inventory"],
                        "snapshots": [{"page_url": "/guide", "html": "<a href='/reference'>Reference</a>"}],
                    })
                    assert not snapshots.isError and snapshots.structuredContent["observed_link_counts"] == {
                        "https://example.com/guide": 1,
                    }
                    assert snapshots.structuredContent["audit"]["orphan_candidates"] is None
                    guide = "https://example.com/guide"
                    localization = await session.call_tool("inspect_translation_group", {
                        "group": {"group_id": "guide", "source_locale": "en", "variants": [
                            {"locale": "en", "url": guide},
                        ]},
                        "snapshots": [{"page_url": guide, "html": (
                            f'<head><link rel="canonical" href="{guide}">'
                            f'<link rel="alternate" hreflang="en" href="{guide}"></head>'
                        )}],
                    })
                    assert not localization.isError
                    assert localization.structuredContent["snapshot_pages"] == {"en": guide}
                    assert localization.structuredContent["findings"] == []
                    evidence = await session.call_tool("find_notebook_evidence", {
                        "question": "Markdown headings",
                        "export": {"title": "Notebook", "sources": [{"id": "s", "title": "Spec",
                                   "url": "https://example.com/spec"}], "findings": [{"id": "f",
                                   "statement": "Generated summary", "citations": [{"source_id": "s",
                                   "excerpt": "Markdown headings use hash marks."}]}]},
                    })
                    assert not evidence.isError and evidence.structuredContent["passages"][0]["finding_ids"] == ["f"]
                    analysis_started = time.perf_counter()
                    analysis = await session.call_tool("analyze_draft", {"markdown": draft.markdown})
                    analysis_seconds = time.perf_counter() - analysis_started
                    assert not analysis.isError and "error" not in analysis.structuredContent
                    submission = {"request": draft.model_dump(), "idempotency_key": secrets.token_urlsafe(24)}
                    delivery_started = time.perf_counter()
                    started = await session.call_tool("start_delivery", submission)
                    admission_seconds = time.perf_counter() - delivery_started
                    assert not started.isError, started
                    result = started.structuredContent
                    args = {key: result[key] for key in ("job_id", "job_token")}
                    denied = await session.call_tool("get_delivery", {**args, "job_token": "wrong"})
                    assert denied.structuredContent["status"] == "not_found"
                    assert result["status"] == "running"
                    repeated = (await session.call_tool("start_delivery", submission)).structuredContent
                    assert repeated["replayed"] and repeated["job_id"] == args["job_id"]
                    assert repeated["job_token"] == args["job_token"]
                    changed = {**submission, "request": {**submission["request"], "hero_credit": "Other credit"}}
                    conflict = (await session.call_tool("start_delivery", changed)).structuredContent
                    assert conflict["status"] == "conflict"

                    async def read_status():
                        return (await session.call_tool("get_delivery", args)).structuredContent

                    assert (await read_status())["status"] == "running"
                    packet_deadline = time.monotonic() + 90
                    while time.monotonic() < packet_deadline:
                        packets = list(inbox.glob("*/review-packet.zip"))
                        if packets:
                            break
                        failed = await read_status()
                        assert failed["status"] == "running", failed
                        await asyncio.sleep(0.25)
                    assert len(packets) == 1, await read_status()
                    review_ready_at = time.perf_counter()
                    with ZipFile(packets[0]) as review_packet:
                        decision = json.loads(review_packet.read("verdict-template.json"))
                        assert decision["content"] is None
                        assert review_packet.read(f"artifacts/{draft.slug}.md") == draft.markdown.encode()
                        assert review_packet.read(f"artifacts/{draft.slug}.pdf").startswith(b"%PDF")
                        assert len([n for n in review_packet.namelist() if n.startswith("artifacts/preview/")]) == 4
                    decision.update(content=29, seo=24, trust=14, technical=14, citation_readiness=14,
                                    notes="Synthetic editor input for end-to-end testing.")
                    decision_file = tmp_path / "edited-verdict.json"
                    submit_command = [sys.executable, "-m", "server.human_review", "submit", str(packets[0].parent),
                                      str(decision_file)]

                    def submit(changes, expected_error=None):
                        decision_file.write_text(json.dumps({**decision, **changes}), encoding="utf-8")
                        submission = subprocess.run(submit_command, capture_output=True, text=True, timeout=10)
                        if expected_error:
                            assert submission.returncode and expected_error in submission.stderr, submission
                        else:
                            assert submission.returncode == 0, submission.stderr

                    submit({"revision_sha256": "0" * 64}, "belongs to another revision")
                    review_started = time.perf_counter()
                    submit({})
                    review_submission_seconds = time.perf_counter() - review_started
                    submit({"notes": "Attempt to overwrite"}, "Review failed")
                    for _ in range(100):
                        verdict = await read_status()
                        if verdict["status"] != "running":
                            break
                        await asyncio.sleep(0.1)
                    assert verdict["status"] == "verified", verdict
                    verified_at = time.perf_counter()
                    repeated = (await session.call_tool("start_delivery", submission)).structuredContent
                    assert repeated["replayed"] and repeated["status"] == "verified"
                    assert repeated["job_id"] == args["job_id"]
                    denied_link = await session.call_tool("create_download_link", {**args, "job_token": "wrong"})
                    assert denied_link.structuredContent["status"] == "not_found"
                    link = await session.call_tool("create_download_link", args)
                    assert link.structuredContent["status"] == "ready"
                    signed_url = link.structuredContent["download_url"]

            metrics = await authenticated.get(f"{base_url}/metrics")
            assert metrics.status_code == 200 and 'blog_delivery_jobs{status="verified"} 1' in metrics.text
            assert args["job_id"] not in metrics.text and args["job_token"] not in metrics.text
            url = verdict["artifact_url"]
            assert (await authenticated.get(url)).status_code == 404
            async with httpx.AsyncClient(headers={"Authorization": f"Bearer {another_token}"},
                                         trust_env=False, timeout=20) as other:
                assert (await other.get(f"{base_url}/metrics")).status_code == 403
                assert (await other.get(url, headers={"X-Blog-Job-Token": args["job_token"]})).status_code == 404
                async with streamable_http_client(f"{base_url}/mcp", http_client=other) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        for tool in ("get_delivery", "create_download_link", "delete_delivery"):
                            denied = await session.call_tool(tool, args)
                            assert denied.structuredContent["status"] == "not_found"
            download_started = time.perf_counter()
            response = await authenticated.get(url, headers={"X-Blog-Job-Token": args["job_token"]})
            downloaded_at = time.perf_counter()
            assert response.status_code == 200
            async with httpx.AsyncClient(trust_env=False) as browser:
                signed_response = await browser.get(signed_url)
                assert signed_response.content == response.content
                tampered = signed_url[:-1] + ("0" if signed_url[-1] != "0" else "1")
                assert (await browser.get(tampered)).status_code == 404
                wrong_id = signed_url.replace(args["job_id"], "0" * 32)
                assert (await browser.get(wrong_id)).status_code == 404
            assert response.headers["cache-control"] == "no-store"
            assert hashlib.sha256(response.content).hexdigest() == verdict["archive_sha256"]
            with ZipFile(io.BytesIO(response.content)) as bundle:
                manifest = json.loads(bundle.read("delivery-report.json"))
                assert [entry["gate"] for entry in manifest["gates"]] == [1, 2, 3, 4, 5]
                assert all(entry["passed"] for entry in manifest["gates"])
                for name, expected in manifest["files"].items():
                    assert hashlib.sha256(bundle.read(name)).hexdigest() == expected
                assert bundle.read(f"{draft.slug}.md") == draft.markdown.encode()
                assert json.loads(bundle.read("review.json"))["revision_sha256"] == manifest["revision_sha256"]
                for name, value in {
                    "analysis_seconds": analysis_seconds,
                    "admission_seconds": admission_seconds,
                    "submit_to_review_packet_seconds": review_ready_at - delivery_started,
                    "review_submission_seconds": review_submission_seconds,
                    "submit_to_verified_seconds": verified_at - delivery_started,
                    "submit_to_archive_seconds": downloaded_at - delivery_started,
                    "archive_download_seconds": downloaded_at - download_started,
                    "archive_bytes": len(response.content),
                    "html_bytes": bundle.getinfo(f"{draft.slug}.html").file_size,
                    "pdf_bytes": bundle.getinfo(f"{draft.slug}.pdf").file_size,
                }.items():
                    record_property(name, str(value))
            async with streamable_http_client(f"{base_url}/mcp", http_client=authenticated) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    denied = await session.call_tool("delete_delivery", {**args, "job_token": "wrong"})
                    assert denied.structuredContent["status"] == "not_found"
                    deleted = await session.call_tool("delete_delivery", args)
                    assert deleted.structuredContent["status"] == "deleted"
            expired = await authenticated.get(url, headers={"X-Blog-Job-Token": args["job_token"]})
            assert expired.status_code == 404
            assert (await authenticated.get(signed_url)).status_code == 404

    try:
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started
        asyncio.run(exercise())
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()


@pytest.mark.parametrize(("mode", "message"), [
    ("low", "below 90"),
    ("p0", "P0 issues"),
    ("stale", "different artifact revision"),
])
def test_bad_or_stale_verdict_blocks_delivery(draft, mode, message):
    report, archive = deliver(draft, reviewer(mode))
    assert archive is None and report["status"] == "blocked"
    assert report["gates"][-1]["gate"] == 4, report
    assert message in report["gates"][-1]["violations"][0]


@pytest.mark.parametrize(("original_score", "status", "comparison"), [
    (97, "blocked", "regressed"),
    (94, "verified", "passed"),
])
def test_rewrite_review_compares_original_after_independent_review(draft, original_score, status, comparison):
    baseline = ReviewBaseline(revision_sha256="a" * 64, rubric_version=RUBRIC_VERSION, score=original_score)
    report, archive = run_worker(draft, reviewer("pass"), review_timeout=25, baseline=baseline)
    assert report["status"] == status, report
    assert report["review"]["score"] == 94
    assert report["rewrite_review"] == {
        "baseline": baseline.model_dump(), "rewrite_score": 94, "status": comparison,
    }
    if status == "blocked":
        assert archive is None
        assert report["gates"][-1]["gate"] == 4
        assert "below the original 97/100" in report["gates"][-1]["violations"][0]
    else:
        with ZipFile(io.BytesIO(archive)) as bundle:
            archived = json.loads(bundle.read("delivery-report.json"))
            assert archived["rewrite_review"] == report["rewrite_review"]


@pytest.mark.parametrize("clipped", [False, True])
def test_grouped_chart_passes_visual_delivery_without_hiding_accessible_text(draft, clipped):
    from bs4 import BeautifulSoup

    from server.chart_export import ChartRequest, export_chart

    series = [
        {"name": f"Cohort {index} with a full descriptive name",
         "data": [{"label": "First", "value": index}, {"label": "Second", "value": index + 1}]}
        for index in range(1, 7)
    ]
    chart = export_chart(ChartRequest(id="cohort-measurements", title="Measurements by cohort",
                                      type="grouped_bar", unit="seconds",
                                      source={"title": "Synthetic measurement fixture"}, series=series))
    markup = chart["content"]
    if clipped:
        markup = markup.replace("</svg>", '<text x="640" y="80">Clipped legend</text></svg>')
    draft.markdown += "\n\n" + markup
    report, archive = deliver(draft, reviewer("pass"))
    visual = next(result for result in report["gates"] if result["gate"] == 3)
    if clipped:
        assert report["status"] == "blocked" and archive is None
        assert any("SVG overflow" in item and "Clipped legend" in item for item in visual["violations"])
        return

    assert report["status"] == "verified", report
    with ZipFile(io.BytesIO(archive)) as bundle:
        published = BeautifulSoup(bundle.read(f"{draft.slug}.html"), "html.parser")
        chart_svg = published.find("svg", attrs={"aria-labelledby": "cohort-measurements-title cohort-measurements-desc"})
        assert chart_svg.desc.string == chart["text_equivalent"]
        assert all(item["name"] in chart_svg.desc.string for item in series)
        assert json.loads(chart_svg["data-blog-chart-values"]) == [list(range(1, 7)), list(range(2, 8))]
        assert bundle.read(f"{draft.slug}.pdf").startswith(b"%PDF")
        assert len([name for name in bundle.namelist() if name.startswith("preview/")]) == 4


def test_chart_with_long_metadata_preserves_full_caption_in_delivery(draft):
    from bs4 import BeautifulSoup

    from server.chart_export import ChartRequest, export_chart

    title = ("Measured editorial performance by region " * 4)[:160].rstrip()
    unit = ("millisecondsMeasuredAcrossTheEntireWindow" * 4)[:160]
    source = ("Archived regional measurements from the editorial pilot " * 4)[:160].rstrip()
    date = ("Measurement window and supplemental release date " * 4)[:160].rstrip()
    chart = export_chart(ChartRequest(
        id="metadata-capacity", title=title, type="horizontal_bar", unit=unit,
        source={"title": source, "date": date},
        data=[{"label": "Before", "value": 72}, {"label": "After", "value": 52}],
    ))
    draft.markdown += "\n\n" + chart["content"]
    report, archive = deliver(draft, reviewer("pass"))
    assert report["status"] == "verified", report
    with ZipFile(io.BytesIO(archive)) as bundle:
        article = BeautifulSoup(bundle.read(f"{draft.slug}.html"), "html.parser")
        figure = article.find("svg", attrs={"aria-labelledby": "metadata-capacity-title metadata-capacity-desc"}).parent
        assert figure.svg.title.string == title
        assert figure.svg.desc.string == chart["text_equivalent"]
        assert list(figure.figcaption.stripped_strings) == [title, f"Units: {unit}", f"Source: {source}, {date}."]
        assert json.loads(figure.svg["data-blog-chart-values"]) == [[72, 52]]
        assert bundle.read(f"{draft.slug}.pdf").startswith(b"%PDF")


def test_donut_delivery_draws_full_ring_and_preserves_twelve_categories(draft):
    from bs4 import BeautifulSoup
    from patchright.sync_api import sync_playwright

    from server.chart_export import ChartRequest, export_chart

    dense = [{"label": f"Documented category {index} with full context", "value": index} for index in range(1, 13)]
    full = [{"label": "No events", "value": 0}, {"label": "All events", "value": 100}]
    for chart_id, data in (("full-share", full), ("category-shares", dense)):
        chart = export_chart(ChartRequest(id=chart_id, type="donut", title="Share by category", unit="events",
                                          source={"title": "Synthetic allocation"}, data=data))
        draft.markdown += "\n\n" + chart["content"]
    report, archive = deliver(draft, reviewer("pass"))
    assert report["status"] == "verified", report
    with ZipFile(io.BytesIO(archive)) as bundle:
        html = bundle.read(f"{draft.slug}.html").decode("utf-8")
        assert bundle.read(f"{draft.slug}.pdf").startswith(b"%PDF")
    article = BeautifulSoup(html, "html.parser")
    complete_ring = 'svg[aria-labelledby="full-share-title full-share-desc"] path'
    svg = article.select_one('svg[aria-labelledby="category-shares-title category-shares-desc"]')
    assert len(article.select(complete_ring)) == 1
    assert len({shape["fill"] for shape in svg.select("path")}) == 12
    assert len(svg.select("rect")) == 12
    assert all(item["label"] in svg.desc.string for item in dense)
    assert json.loads(svg["data-blog-chart-values"]) == [list(range(1, 13))]

    with sync_playwright() as runtime:
        browser = runtime.chromium.launch()
        page = browser.new_page(offline=True)
        page.set_content(html)
        bounds, ring, center = page.locator(complete_ring).evaluate("""shape => [
            shape.getBBox().width,
            shape.isPointInFill(new DOMPoint(308, 185)),
            shape.isPointInFill(new DOMPoint(238, 185)),
        ]""")
        browser.close()
    assert bounds > 180 and ring and not center


def test_chart_delivery_preserves_twelve_categories_without_label_overlap(draft):
    from bs4 import BeautifulSoup
    from patchright.sync_api import sync_playwright

    from server.chart_export import ChartRequest, export_chart

    values = [index * 67_345_123_456_789 for index in range(1, 13)]
    labels = [f"Category {index:02d} with a complete long label" for index in range(1, 13)]
    data = [{"label": label, "value": value} for label, value in zip(labels, values)]
    kinds = ("horizontal_bar", "grouped_bar", "donut", "line", "lollipop", "area", "radar")
    for kind in kinds:
        points = {"data": data}
        if kind == "grouped_bar":
            points = {"series": [{"name": f"Series {index}", "data": data} for index in range(1, 7)]}
        chart = export_chart(ChartRequest(
            id=f"capacity-{kind.replace('_', '-')}", type=kind, title=f"{kind} capacity", unit="events",
            source={"title": "Synthetic measurements"}, **points,
        ))
        draft.markdown += "\n\n" + chart["content"]
    report, archive = deliver(draft, reviewer("pass"))
    assert report["status"] == "verified", report
    with ZipFile(io.BytesIO(archive)) as bundle:
        html = bundle.read(f"{draft.slug}.html").decode("utf-8")
        assert bundle.read(f"{draft.slug}.pdf").startswith(b"%PDF")
    article = BeautifulSoup(html, "html.parser")
    for kind, svg in zip(kinds, article.select("figure.blog-chart svg"), strict=True):
        assert all(label in svg.desc.string for label in labels)
        expected = [[value] * 6 for value in values] if kind == "grouped_bar" else [values]
        assert json.loads(svg["data-blog-chart-values"]) == expected
        assert [entry.get_text(strip=True) for entry in svg.parent.select("ol li")] == labels

    with sync_playwright() as runtime:
        browser = runtime.chromium.launch()
        page = browser.new_page(offline=True, viewport={"width": 390, "height": 800})
        page.set_content(html)
        measure_overlaps = """charts => charts.flatMap(chart => {
            const nodes = [...chart.querySelectorAll('text')];
            const boxes = nodes.map(node => node.getBoundingClientRect());
            const overlaps = [];
            for (let i = 0; i < boxes.length; i++) {
                for (let j = i + 1; j < boxes.length; j++) {
                    const a = boxes[i], b = boxes[j];
                    const width = Math.min(a.right, b.right) - Math.max(a.left, b.left);
                    const height = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
                    if (width > 1 && height > 1) {
                        overlaps.push([chart.getAttribute('aria-labelledby'), nodes[i].textContent, nodes[j].textContent]);
                    }
                }
            }
            return overlaps;
        })"""
        for width in (390, 768, 1440):
            page.set_viewport_size({"width": width, "height": 800})
            overlaps = page.locator("figure.blog-chart svg").evaluate_all(measure_overlaps)
            assert not overlaps, (width, overlaps)
        browser.close()


def test_failed_render_does_not_call_reviewer(draft, monkeypatch):
    monkeypatch.setattr("server.delivery_core.blog_render._render_pdf", lambda *_: False)
    report, archive = deliver(draft, reviewer("pass"))
    assert archive is None
    assert report["status"] == "blocked"
    assert report["gates"][-1]["gate"] == 2
    assert "did not generate a PDF" in report["gates"][-1]["violations"][0]



def test_changed_artifact_blocks_delivery_after_review(draft, monkeypatch):
    from server import delivery_core

    freeze = delivery_core.snapshot
    captured = False

    def snapshot_and_twist(folder, names):
        nonlocal captured
        files = freeze(folder, names)
        if not captured:
            captured = True
            (folder / f"{draft.slug}.md").write_bytes(draft.markdown.encode() + b"\nChanged after snapshot.\n")
        return files

    monkeypatch.setattr(delivery_core, "snapshot", snapshot_and_twist)
    report, archive = deliver(draft, reviewer("pass"))
    assert archive is None and report["status"] == "blocked"
    assert report["gates"][-1]["gate"] == 4, report["gates"]
    assert "changed after the review snapshot" in report["gates"][-1]["violations"][0]


def test_chromium_pdf_prints_static_local_image_with_page_scripts_disabled(tmp_path):
    image = tmp_path / "illustration.png"
    Image.new("RGB", (48, 48), (20, 60, 140)).save(image)
    html = tmp_path / "preview.html"
    html.write_text(
        '<!doctype html><h1>Print Preview</h1><img src="illustration.png" alt="Blue square">'
        '<script>document.querySelector("img").remove()</script>',
        encoding="utf-8",
    )
    pdf = tmp_path / "preview.pdf"

    assert _render_pdf_to_path(html, pdf, "playwright")
    content = pdf.read_bytes()
    assert content.startswith(b"%PDF-")
    assert b"/Subtype /Image" in content


def test_human_review_timeout_and_late_submission(tmp_path):
    from server.delivery_core import Review, json_bytes, sha256

    source = b"# Local draft"
    hashes = {"draft.md": sha256(source)}
    packet = {
        "revision_sha256": sha256(json_bytes(hashes)),
        "rubric_version": "test",
        "rubric": "Test rubric",
        "verdict_schema": Review.model_json_schema(),
        "files": {"draft.md": base64.b64encode(source).decode("ascii")},
    }
    inbox = tmp_path / "inbox"
    result = subprocess.run(
        [sys.executable, "-m", "server.human_review", "wait", "--inbox", str(inbox), "--wait-seconds", "1"],
        input=json_bytes(packet), capture_output=True, timeout=10,
    )
    assert result.returncode != 0 and not result.stdout
    assert b"deadline elapsed" in result.stderr

    review_packet, = inbox.glob("*/review-packet.zip")
    with ZipFile(review_packet) as archive:
        decision = json.loads(archive.read("verdict-template.json"))
    decision.update(content=29, seo=24, trust=14, technical=14, citation_readiness=14,
                    notes="Synthetic decision submitted after expiry.")
    verdict = tmp_path / "verdict.json"
    verdict.write_text(json.dumps(decision), encoding="utf-8")
    late = subprocess.run(
        [sys.executable, "-m", "server.human_review", "submit", str(review_packet.parent), str(verdict)],
        capture_output=True, timeout=10,
    )
    assert late.returncode != 0 and b"deadline elapsed" in late.stderr
    assert not (review_packet.parent / "verdict.json").exists()


def test_human_review_prune_is_explicit_and_respects_case_retention(tmp_path):
    from server.delivery_core import Review, json_bytes, sha256
    from server.human_review import prepare

    source = b"# Local draft"
    hashes = {"draft.md": sha256(source)}
    packet = {
        "revision_sha256": sha256(json_bytes(hashes)),
        "rubric_version": "test",
        "rubric": "Test rubric",
        "verdict_schema": Review.model_json_schema(),
        "files": {"draft.md": base64.b64encode(source).decode("ascii")},
    }
    inbox = tmp_path / "inbox"
    now = time.time()
    expired = prepare(inbox, packet, now - 7200)
    (expired / "verdict.json").write_text("Synthetic stored verdict", encoding="utf-8")
    held = prepare(inbox, packet, now - 60)
    active = prepare(inbox, packet, now + 3600)
    customized = prepare(inbox, packet, now - 7200)
    (customized / "editor-notes.md").touch()
    malformed = prepare(inbox, packet, now - 7200)
    (malformed / "review-packet.zip").write_bytes(b"invalid archive")
    unrelated = inbox / "unrelated"
    unrelated.mkdir()
    (unrelated / "review-packet.zip").write_bytes((expired / "review-packet.zip").read_bytes())
    command = [
        sys.executable, "-m", "server.human_review", "prune",
        "--inbox", str(inbox), "--retain-hours", "1",
    ]

    preview = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert preview.returncode == 1 and preview.stdout.strip() == f"Eligible {expired.name}"
    assert malformed.name in preview.stderr
    assert (expired / "review-packet.zip").exists()
    assert (expired / "verdict.json").exists()

    applied = subprocess.run([*command, "--apply"], capture_output=True, text=True, timeout=10)
    assert applied.returncode == 1 and applied.stdout.strip() == f"Removed {expired.name}"
    assert not expired.exists()
    assert set(inbox.iterdir()) == {held, active, customized, malformed, unrelated}
    (malformed / "review-packet.zip").unlink()
    malformed.rmdir()
    repeated = subprocess.run([*command, "--apply"], capture_output=True, text=True, timeout=10)
    assert repeated.returncode == 0 and not repeated.stdout and not repeated.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="creating symlinks requires special privileges")
def test_human_review_prune_leaves_linked_packets(tmp_path):
    from server.human_review import prune_inbox

    inbox = tmp_path / "inbox"
    inbox.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_packet = outside / "review-packet.zip"
    outside_packet.write_bytes(b"outside the inbox")
    linked_case = inbox / "0123456789ab-link"
    linked_case.symlink_to(outside, target_is_directory=True)
    case = inbox / "0123456789ab-real"
    case.mkdir()
    linked_packet = case / "review-packet.zip"
    linked_packet.symlink_to(outside_packet)

    assert prune_inbox(inbox, 0, apply=True) == 0
    assert linked_case.is_symlink() and linked_packet.is_symlink()
    assert outside_packet.read_bytes() == b"outside the inbox"
