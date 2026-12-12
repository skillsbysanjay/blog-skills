"""Loopback Streamable HTTP MCP adapter for the P2a delivery prototype."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from functools import partial
import hmac
import json
import logging
import os
import sys
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from typing import Annotated, Any, Literal
from uuid import uuid4

import anyio
import httpx
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
import uvicorn

from server.analytics_export import AnalyticsFormat, AnalyticsProvider, MAX_EXPORT_LENGTH, export_page
from server.attachments import Attachments, HostFile
from server.chart_export import ChartRequest, export_chart
from server.cluster_plan import (
    MAX_CLUSTER_FILES, MAX_CLUSTER_TOTAL_BYTES, BatchPause, Checkpoint, ClusterPlan, Digest, PostID,
    check_cluster_drafts, cluster_map, cluster_status, guard_cluster_pause, pause_batch, reconcile_checkpoint,
    record_draft, resume_batch,
)
from server.delivery_core import DeliveryError, DeliveryInput, MAX_HERO, MAX_MARKDOWN, ReviewBaseline, analyze, json_bytes, sha256
from server.discourse import DiscourseRequest, summarize
from server.editorial_calendar import CalendarRequest, schedule
from server.google_grants import GoogleGrants, Provider
from server.google_indexing import IndexingPlan, preview_indexing
from server.google_performance import CruxRequest, PageSpeedRequest, crux, pagespeed
from server.google_quotas import QuotaView, quota_view
from server.google_report_export import REPORT_LIMIT, PerformanceReport, run_report_worker
from server.google_reports import (
    GA4ReportRequest, GoogleReportError, InspectURLRequest, SearchReportRequest,
    ga4_report, inspect_indexed_url, search_report,
)
from server.google_research import (
    EntityRequest, KeywordHistoryRequest, KeywordRequest, YoutubeSearchRequest, analyze_entities, keyword_history,
    keyword_ideas, youtube_search,
)
from server.job_store import DOWNLOADABLE_STATUSES, JOB_TTL, JobStore, token_digest
from server.locale_audit import (
    MAX_LOCALE_SITEMAPS, Locale, LocaleCoverage, TranslationGroup, inspect_coverage, inspect_group,
    inspect_locale_sitemaps, inspect_markdown_coverage, match_snapshot_pages,
)
from server.media_export import (
    DEFAULT_MEDIA_DAILY_CALL_LIMIT, HeroPlan, MediaCallLimitExceeded, MediaPlan, approve_media,
    inspect_media_reference, load_media_hero, preview_media, run_media, validate_media_inputs,
)
from server.notebook_connection import (
    NotebookRequest, PersonalNotebookListRequest, PersonalNotebookRequest, list_personal_notebooks,
    read_notebook, read_personal_notebook_sources,
)
from server.notebook_sources import (
    MAX_NOTEBOOK_FILE_BYTES, MAX_PASSAGE_RESULTS, NotebookExport, NotebookQuestion,
    find_notebook_passages, inspect_notebook_export,
)
from server.oauth import JWTVerifier, OAuthConfig, READ_SCOPE, WRITE_SCOPE
from server.openverse_images import ImageSearch, find_openverse_images
from server.platform_export import (
    Platform, PlatformAttachmentSource, PlatformDraft, PlatformDraftMetadata, format_platform,
    pack_platform_draft, platform_draft_from_attachment,
)
from server.site_audit import (
    MAX_SITEMAP_BYTES, MAX_SNAPSHOT_BYTES, MAX_SNAPSHOT_TOTAL_BYTES, MAX_SNAPSHOTS,
    Inventory, PageSnapshot, SearchExport, URL,
    add_snapshot_links, compare_exports, import_sitemap, inspect_inventory,
)
from server.site_reader import MAX_APPROVED_PAGES, ApprovedSiteReader
from server.stock_images import PixabayCache, StockSearch, UnsplashUse, find_candidates, record_unsplash_use
from server.style_profile import MAX_CORPUS, MAX_POSTS, VoiceSample, learn_voice
from server.taxonomy import TaxonomyInventory, inspect_taxonomy
from server.translation_parity import audit_translation
from server.delivery_worker import run_worker

NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}
DOWNLOAD_TTL = 120
MAX_MCP_BODY_BYTES = 10 * 1024 * 1024
MCP_UPLOAD_SECONDS = 60
JOB_PRUNE_INTERVAL_SECONDS = 60

logger = logging.getLogger(__name__)


class DeliveryJobRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    job_token: Annotated[str, Field(min_length=1, max_length=100)]

    def credentials(self) -> tuple[str, str]:
        return self.job_id, self.job_token


def unavailable_baseline() -> dict[str, str]:
    return {"status": "baseline_unavailable", "message": "Use an original with verified delivery under the current rubric."}


async def prune_delivery_jobs(store: JobStore) -> None:
    while True:
        await anyio.sleep(JOB_PRUNE_INTERVAL_SECONDS)
        try:
            await anyio.to_thread.run_sync(store.prune_expired)
        except sqlite3.OperationalError:
            logger.warning("Delivery job cleanup could not complete. The next scheduled pass will retry.")


def mcp_upload_window(receive):
    deadline = anyio.current_time() + MCP_UPLOAD_SECONDS
    complete = False

    async def receive_with_deadline():
        nonlocal complete
        if complete:
            return await receive()
        with anyio.move_on_after(max(0, deadline - anyio.current_time())) as scope:
            message = await receive()
        if scope.cancel_called:
            raise HTTPException(408, "MCP request body upload timed out.", headers=NO_STORE)
        complete = message["type"] == "http.disconnect" or not message.get("more_body")
        return message

    return receive_with_deadline


def bearer(value: str | None) -> str:
    prefix = "Bearer "
    return value[len(prefix):] if value and value.startswith(prefix) else ""


TOOL_SCOPES = {
    "analyze_draft": READ_SCOPE,
    "learn_blog_voice": READ_SCOPE,
    "learn_blog_voice_from_files": READ_SCOPE,
    "schedule_editorial_calendar": READ_SCOPE,
    "inspect_topic_cluster": READ_SCOPE,
    "inspect_topic_cluster_files": READ_SCOPE,
    "reconcile_topic_cluster": READ_SCOPE,
    "pause_topic_cluster": READ_SCOPE,
    "resume_topic_cluster": READ_SCOPE,
    "render_topic_cluster_map": READ_SCOPE,
    "record_cluster_draft": READ_SCOPE,
    "record_cluster_draft_file": READ_SCOPE,
    "inspect_blog_inventory": READ_SCOPE,
    "import_blog_sitemap": READ_SCOPE,
    "import_blog_sitemap_file": READ_SCOPE,
    "inspect_blog_link_snapshots": READ_SCOPE,
    "inspect_blog_link_snapshot_file": READ_SCOPE,
    "inspect_approved_blog_pages": READ_SCOPE,
    "compare_search_exports": READ_SCOPE,
    "summarize_blog_discourse": READ_SCOPE,
    "inspect_translation_group": READ_SCOPE,
    "inspect_translation_group_files": READ_SCOPE,
    "inspect_translation_coverage": READ_SCOPE,
    "inspect_translation_coverage_files": READ_SCOPE,
    "inspect_translation_sitemaps": READ_SCOPE,
    "inspect_translation_sitemap_files": READ_SCOPE,
    "check_translation_parity": READ_SCOPE,
    "inspect_blog_taxonomy": READ_SCOPE,
    "format_blog_platform_draft": READ_SCOPE,
    "export_blog_platform_draft": WRITE_SCOPE,
    "export_blog_platform_draft_file": WRITE_SCOPE,
    "inspect_analytics_export": READ_SCOPE,
    "inspect_analytics_export_file": READ_SCOPE,
    "read_search_console_report": READ_SCOPE,
    "read_ga4_report": READ_SCOPE,
    "inspect_google_index": READ_SCOPE,
    "measure_pagespeed": READ_SCOPE,
    "read_crux": READ_SCOPE,
    "search_youtube_sources": READ_SCOPE,
    "analyze_google_entities": READ_SCOPE,
    "read_google_keyword_ideas": READ_SCOPE,
    "read_google_keyword_history": READ_SCOPE,
    "view_google_quotas": READ_SCOPE,
    "export_google_performance_report": WRITE_SCOPE,
    "prepare_google_indexing_notification": READ_SCOPE,
    "inspect_notebook_sources": READ_SCOPE,
    "find_notebook_evidence": READ_SCOPE,
    "find_notebook_evidence_file": READ_SCOPE,
    "read_gemini_notebook": READ_SCOPE,
    "list_gemini_notebooks_personal": READ_SCOPE,
    "read_gemini_notebook_personal_sources": READ_SCOPE,
    "render_blog_chart": READ_SCOPE,
    "prepare_blog_media": READ_SCOPE,
    "generate_blog_media": WRITE_SCOPE,
    "inspect_blog_media_reference": READ_SCOPE,
    "search_openverse_hero_images": READ_SCOPE,
    "search_stock_hero_images": READ_SCOPE,
    "record_unsplash_hero_use": WRITE_SCOPE,
    "generate_blog_media_with_reference": WRITE_SCOPE,
    "start_delivery_with_media_hero": WRITE_SCOPE,
    "repair_delivery_with_media_hero": WRITE_SCOPE,
    "start_delivery": WRITE_SCOPE,
    "repair_delivery": WRITE_SCOPE,
    "start_delivery_with_files": WRITE_SCOPE,
    "repair_delivery_with_files": WRITE_SCOPE,
    "get_delivery": READ_SCOPE,
    "delete_delivery": WRITE_SCOPE,
    "create_download_link": READ_SCOPE,
}


class HostedMCP(FastMCP):
    """Allow discovery and require scoped OAuth before any tool handler runs."""

    def __init__(self, config: OAuthConfig, **settings):
        super().__init__(**settings)
        self.oauth_config = config

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        request = self.get_context().request_context.request
        identity = getattr(request.state, "oauth_identity", None) if isinstance(request, Request) else None
        scope = TOOL_SCOPES.get(name)
        if scope is None:
            return CallToolResult(isError=True, content=[TextContent(type="text", text="Unknown tool.")])
        if identity is None or scope not in identity.scopes:
            code = "invalid_token" if identity is None else "insufficient_scope"
            return CallToolResult(
                isError=True,
                content=[TextContent(type="text", text="Authorize this tool with the requested OAuth scope.")],
                _meta={"mcp/www_authenticate": [self.oauth_config.challenge(scope, code)]},
            )
        return await super().call_tool(name, arguments)


class LocalDelivery:
    def __init__(
        self, reviewer: tuple[str, ...], review_timeout: int, store: JobStore, access_digest: bytes,
        worker_launcher: Path | None = None, *, media_daily_call_limit: int = DEFAULT_MEDIA_DAILY_CALL_LIMIT,
    ):
        self.reviewer = reviewer
        self.review_timeout = review_timeout
        self.store = store
        self.access_digest = access_digest
        self.worker_launcher = worker_launcher
        self.media_daily_call_limit = media_daily_call_limit

    def retry_token(self, job_id: str, retry_digest: bytes) -> str:
        return hmac.digest(self.access_digest, b"job:" + job_id.encode() + retry_digest, "sha256").hex()

    def retry_info(self, idempotency_key: str, owner: str, payload_hash: bytes, *, namespace: bytes = b"retry:") -> tuple[bytes, bytes]:
        digest = hmac.digest(self.access_digest, namespace + owner.encode() + bytes(1) + idempotency_key.encode(),
                             "sha256")
        return digest, payload_hash

    def retry_response(
        self, outcome: tuple[str, str | None], retry: tuple[bytes, bytes], owner: str,
    ) -> dict[str, Any]:
        result, existing_id = outcome
        if result == "conflict":
            return {"status": "conflict", "message": "This retry key belongs to a different request."}
        assert result == "replayed" and existing_id is not None
        previous_token = self.retry_token(existing_id, retry[0])
        job = self.store.lookup(existing_id, previous_token, owner=owner)
        if job is None:
            return {"status": "not_found"}
        return {"job_id": existing_id, "job_token": previous_token, "status": job.report["status"],
                "replayed": True}

    def delivery_retry(
        self, request: DeliveryInput, idempotency_key: str, owner: str,
        repair_of: tuple[str, str] | None = None, *, baseline: DeliveryJobRef | None = None,
        request_hash: bytes | None = None,
    ) -> tuple[bytes, bytes]:
        if request_hash is None:
            if baseline is not None:
                payload = json.dumps(["rewrite", request.model_dump(), baseline.model_dump()], sort_keys=True)
            elif repair_of is not None:
                payload = json.dumps([request.model_dump(), repair_of], sort_keys=True)
            else:
                payload = request.model_dump_json()
            request_hash = token_digest(payload)
        return self.retry_info(idempotency_key, owner, request_hash)

    def start(
        self, request: DeliveryInput, idempotency_key: str | None, owner: str,
        repair_of: tuple[str, str] | None = None,
        *, request_hash: bytes | None = None, baseline: DeliveryJobRef | None = None,
    ) -> dict[str, Any]:
        job_id = uuid4().hex
        retry = None
        token = secrets.token_urlsafe(32)
        if idempotency_key is not None:
            retry = self.delivery_retry(request, idempotency_key, owner, repair_of,
                                        baseline=baseline, request_hash=request_hash)
            token = self.retry_token(job_id, retry[0])
        result, existing_id = self.store.reserve(job_id, token, retry, owner=owner, repair_of=repair_of,
                                                 baseline_of=baseline.credentials() if baseline else None)
        if result in {"conflict", "replayed"}:
            assert retry is not None
            return self.retry_response((result, existing_id), retry, owner)
        if result == "running_job":
            return {"status": "busy", "message": "A delivery is already running."}
        if result == "full":
            return {"status": "busy", "message": "Local job storage is full until a previous job expires."}
        if result == "not_repairable":
            return {"status": result, "message": "Repairs must use the latest blocked or interrupted job for this draft."}
        if result == "repair_limit":
            return {"status": result, "message": "This draft reached the limit of three failed delivery checks."}
        if result == "not_found":
            return {"status": result}
        if result == "baseline_unavailable":
            return unavailable_baseline()
        worker = threading.Thread(target=self.run_job, args=(job_id, request), daemon=True)
        try:
            worker.start()
        except RuntimeError:
            self.store.delete_reservation(job_id)
            return {"status": "blocked", "message": "Could not start the local delivery worker."}
        return {"job_id": job_id, "job_token": token, "status": "running"}

    def run_job(self, job_id: str, request: DeliveryInput) -> None:
        try:
            report, archive = run_worker(
                request, self.reviewer, review_timeout=self.review_timeout, launcher=self.worker_launcher,
                baseline=self.store.review_baseline(job_id),
            )
        except Exception:
            report, archive = {"schema_version": 1, "status": "blocked", "gates": [],
                               "message": "The delivery worker failed."}, None
        if report["status"] == "blocked" and not report.get("gates"):
            # A process crash or timeout did not return a verification verdict.
            report = {**report, "status": "interrupted"}
        expiration = time.time() + JOB_TTL
        stored_report = {**report, "expires_at": datetime.fromtimestamp(expiration, timezone.utc).isoformat()}
        if archive is not None:
            stored_report["archive_sha256"] = sha256(archive)
        self.store.finish(job_id, stored_report, expiration, archive)

    def start_media(self, plan: MediaPlan, approval: str, owner: str, provider_key: str,
                    reference: bytes | None = None) -> dict:
        try:
            approve_media(plan, approval)
            validate_media_inputs(plan, reference)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}
        job_id = uuid4().hex
        retry = self.retry_info(f"media:{approval}", owner, token_digest(approval))
        token = self.retry_token(job_id, retry[0])
        result = self.store.reserve(job_id, token, retry, owner=owner, kind="media")
        if result[0] in {"replayed", "conflict"}:
            return self.retry_response(result, retry, owner)
        if result[0] != "reserved":
            return {"status": "busy", "message": "The delivery worker has no capacity for this media request."}
        thread = threading.Thread(target=self.run_media_job, args=(job_id, plan, approval, owner, provider_key, reference), daemon=True)
        try:
            thread.start()
        except RuntimeError:
            self.store.delete_reservation(job_id)
            return {"status": "media_failed", "message": "The media worker could not start."}
        return {"job_id": job_id, "job_token": token, "status": "running"}

    def run_media_job(self, job_id: str, plan: MediaPlan, approval: str, owner: str, provider_key: str,
                      reference: bytes | None) -> None:
        archive = None
        reset_at = None
        try:
            with httpx.Client(trust_env=False) as client:
                report, archive = run_media(client, provider_key, plan, approval, self.store.path, owner, reference,
                                            daily_call_limit=self.media_daily_call_limit)
            report = {**report, "status": "media_ready", "archive_sha256": sha256(archive)}
        except MediaCallLimitExceeded as exc:
            reset_at = exc.reset_at
            report = {"status": "media_failed", "code": "daily_call_limit", "message": str(exc),
                      "reset_at": reset_at.isoformat()}
        except DeliveryError as exc:
            report = {"status": "media_failed", "message": str(exc)}
        except Exception:
            report = {"status": "media_failed", "message": "The media worker did not finish."}
        expiration = time.time() + JOB_TTL
        if reset_at is not None:
            expiration = min(expiration, reset_at.timestamp())
        self.store.finish(job_id, {
            **report, "job_kind": "media", "expires_at": datetime.fromtimestamp(expiration, timezone.utc).isoformat(),
        }, expiration, archive)

    def start_performance_report(self, plan: PerformanceReport, owner: str, idempotency_key: str | None) -> dict:
        payload = json_bytes(plan.model_dump(mode="json"))
        if len(payload) > REPORT_LIMIT:
            return {"status": "input_error", "message": "The supplied performance results exceed the report size limit."}
        job_id = uuid4().hex
        token = secrets.token_urlsafe(32)
        retry = None
        if idempotency_key is not None:
            retry = self.retry_info(idempotency_key, owner, token_digest(payload.decode("utf-8")),
                                    namespace=b"performance-report-retry:")
            token = self.retry_token(job_id, retry[0])
        outcome = self.store.reserve(job_id, token, retry, owner=owner, kind="performance_report")
        if retry is not None and outcome[0] in {"replayed", "conflict"}:
            return self.retry_response(outcome, retry, owner)
        if outcome[0] != "reserved":
            return {"status": "busy", "message": "The report worker has no capacity for this request."}
        try:
            threading.Thread(target=self.run_performance_report, args=(job_id, plan), daemon=True).start()
        except RuntimeError:
            self.store.delete_reservation(job_id)
            return {"status": "performance_report_failed", "message": "The report worker could not start."}
        return {"job_id": job_id, "job_token": token, "status": "running"}

    def run_performance_report(self, job_id: str, plan: PerformanceReport) -> None:
        archive = None
        try:
            archive, includes_pdf = run_report_worker(plan)
            report = {"status": "performance_report_ready", "archive_sha256": sha256(archive),
                      "report_type": plan.report_type, "includes_pdf": includes_pdf}
            if plan.include_pdf and not includes_pdf:
                report["message"] = "Chromium did not produce a PDF. The archive includes the HTML report."
        except DeliveryError as exc:
            report = {"status": "performance_report_failed", "message": str(exc)}
        except Exception:
            report = {"status": "performance_report_failed", "message": "The report worker did not finish."}
        expiration = time.time() + JOB_TTL
        self.store.finish(job_id, {
            **report, "job_kind": "performance_report", "expires_at": datetime.fromtimestamp(expiration, timezone.utc).isoformat(),
        }, expiration, archive)

    def platform_draft_retry(self, key: str | None, owner: str, payload: list) -> tuple[bytes, bytes] | None:
        if key is None:
            return None
        return self.retry_info(key, owner, token_digest(json_bytes(payload).decode("utf-8")),
                               namespace=b"platform-draft-retry:")

    def save_platform_draft(
        self, platform: Platform, draft: PlatformDraft, owner: str, retry: tuple[bytes, bytes] | None,
        source: PlatformAttachmentSource | None = None,
    ) -> dict[str, Any]:
        job_id = uuid4().hex
        token = secrets.token_urlsafe(32)
        if retry is not None:
            previous = self.store.find_retry(owner, retry)
            if previous is not None:
                return self.retry_response(previous, retry, owner)
            token = self.retry_token(job_id, retry[0])
        try:
            report, archive = pack_platform_draft(platform, draft, source)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}
        expiration = time.time() + JOB_TTL
        report.update(archive_sha256=sha256(archive), expires_at=datetime.fromtimestamp(expiration, timezone.utc).isoformat())
        outcome = self.store.save_completed_archive(job_id, token, report, expiration, archive, owner=owner, retry=retry)
        if retry is not None and outcome[0] in {"replayed", "conflict"}:
            return self.retry_response(outcome, retry, owner)
        if outcome[0] == "full":
            return {"status": "busy", "message": "Local job storage is full until a previous job expires."}
        return {**report, "job_id": job_id, "job_token": token}


def create_app(
    reviewer: tuple[str, ...], access_token: str, port: int, database: Path, review_timeout: int = 120,
    user_tokens: dict[str, str] | None = None,
    oauth_config: OAuthConfig | None = None,
    attachment_hosts: list[str] | None = None,
    google_grants: GoogleGrants | None = None,
    pagespeed_key: str | None = None,
    crux_key: str | None = None,
    youtube_key: str | None = None,
    language_key: str | None = None,
    enable_ads_keyword_ideas: bool = False,
    ads_developer_token: str | None = None,
    media_key: str | None = None,
    enable_notebook_read: bool = False,
    enable_openverse: bool = False,
    unsplash_access_key: str | None = None,
    unsplash_app_name: str | None = None,
    pexels_key: str | None = None,
    pixabay_key: str | None = None,
    audit_hosts: list[str] | None = None,
    notebook_personal_quota_project: str | None = None,
    worker_launcher: Path | None = None,
    media_daily_call_limit: int = DEFAULT_MEDIA_DAILY_CALL_LIMIT,
):
    if len(access_token) < 32:
        raise ValueError("Set BLOG_DELIVERY_LOCAL_TOKEN to a newly generated token of at least 32 characters.")
    if not 1 <= review_timeout <= 900:
        raise ValueError("Review timeout must be between 1 and 900 seconds.")
    if type(media_daily_call_limit) is not int or media_daily_call_limit < 0:
        raise ValueError("The Gemini media daily call limit must be a nonnegative integer.")
    if worker_launcher is not None and (
        sys.platform != "linux" or not worker_launcher.is_absolute()
        or not worker_launcher.is_file() or not os.access(worker_launcher, os.X_OK)
    ):
        raise ValueError("The worker launcher must be an absolute executable file on Linux.")
    if oauth_config and user_tokens:
        raise ValueError("Choose OAuth or named local bearer tokens for MCP.")
    if google_grants and oauth_config is None:
        raise ValueError("Connected Google reports require hosted MCP OAuth.")
    if notebook_personal_quota_project is not None:
        if google_grants is None:
            raise ValueError("Personal notebook source reads require per-user Google grants.")
        if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", notebook_personal_quota_project):
            raise ValueError("Set the Google Cloud project ID for personal notebook quota.")
    for key in (pagespeed_key, crux_key, youtube_key, language_key, ads_developer_token, media_key):
        if key and not re.fullmatch(r"[A-Za-z0-9_-]{10,256}", key):
            raise ValueError("Google API key configuration is invalid.")
    stock_keys = {provider: key for provider, key in (
        ("unsplash", unsplash_access_key), ("pexels", pexels_key), ("pixabay", pixabay_key),
    ) if key}
    if any(not re.fullmatch(r"[A-Za-z0-9_-]{6,256}", key) for key in stock_keys.values()):
        raise ValueError("Stock image API key configuration is invalid.")
    if unsplash_access_key and not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", unsplash_app_name or ""):
        raise ValueError("Set BLOG_UNSPLASH_APP_NAME to the Unsplash attribution name when enabling Unsplash.")
    attachments = Attachments(attachment_hosts) if attachment_hosts else None
    verifier = JWTVerifier(oauth_config) if oauth_config else None
    origin = oauth_config.origin if oauth_config else f"http://127.0.0.1:{port}"
    access_digest = token_digest(access_token)
    principals = {"local": access_digest}
    for name, token in (user_tokens or {}).items():
        if name == "local" or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", name):
            raise ValueError("Invalid or reserved local principal name.")
        if not isinstance(token, str) or len(token) < 32:
            raise ValueError("Every principal requires its own token of at least 32 characters.")
        digest = token_digest(token)
        if any(hmac.compare_digest(digest, prior) for prior in principals.values()):
            raise ValueError("Tokens must be unique across principals.")
        principals[name] = digest

    def principal(header: str | None) -> str | None:
        credential = token_digest(bearer(header))
        return next((name for name, digest in principals.items() if hmac.compare_digest(credential, digest)), None)

    def tool_owner(ctx: Context) -> str:
        request = ctx.request_context.request
        if not isinstance(request, Request):
            raise ValueError("An authenticated HTTP request is required.")
        return request.state.delivery_owner

    state = LocalDelivery(reviewer, review_timeout, JobStore(database.resolve()), access_digest, worker_launcher,
                          media_daily_call_limit=media_daily_call_limit)
    settings = dict(
        name="Blog Verified Delivery",
        instructions="Local editorial delivery. Keep job tokens private. Completed jobs can provide private artifacts.",
        host="127.0.0.1",
        port=port,
        stateless_http=True,
        json_response=True,
        max_request_body_size=MAX_MCP_BODY_BYTES,
    )
    if oauth_config:
        hosted_host = oauth_config.origin.removeprefix("https://")
        mcp = HostedMCP(oauth_config, **settings, transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[hosted_host],
            allowed_origins=[origin],
        ))
    else:
        mcp = FastMCP(**settings)

    def auth_meta(tool: str) -> dict | None:
        return {"securitySchemes": [{"type": "oauth2", "scopes": [TOOL_SCOPES[tool]]}]} if oauth_config else None

    if enable_openverse:
        @mcp.tool(structured_output=True, meta=auth_meta("search_openverse_hero_images"),
                  annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def search_openverse_hero_images(request: ImageSearch) -> dict[str, Any]:
            """Search Openverse for credited stock-image candidates and their source pages."""
            def search() -> dict:
                with httpx.Client(trust_env=False) as http:
                    return find_openverse_images(http, request)

            try:
                return await anyio.to_thread.run_sync(search)
            except DeliveryError as exc:
                return {"status": "stock_search_unavailable", "message": str(exc)}

    if stock_keys:
        cache = PixabayCache(database.resolve().with_suffix(database.suffix + ".pixabay-cache.sqlite3"))
        provider_links = {"unsplash": "https://unsplash.com/", "pexels": "https://www.pexels.com/", "pixabay": "https://pixabay.com/"}
        if unsplash_access_key:
            provider_links["unsplash"] += f"?utm_source={unsplash_app_name}&utm_medium=referral"

        @mcp.tool(structured_output=True, meta=auth_meta("search_stock_hero_images"),
                  annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def search_stock_hero_images(request: StockSearch) -> dict[str, Any]:
            """Search one configured stock-photo service and return credited candidates for editorial review."""
            key = stock_keys.get(request.provider)
            if key is None:
                return {"status": "stock_provider_unavailable", "configured_providers": sorted(stock_keys)}

            def search() -> list[dict]:
                with httpx.Client(trust_env=False) as http:
                    if request.provider == "pixabay":
                        return cache.search(http, request, key)
                    return find_candidates(http, request, key, unsplash_app_name)

            try:
                candidates = await anyio.to_thread.run_sync(search)
            except DeliveryError as exc:
                return {"status": "stock_search_unavailable", "message": str(exc)}
            return {"status": "ok", "source": request.provider, "provider_url": provider_links[request.provider],
                    "query": request.query, "source_review_required": True, "candidates": candidates[:request.limit]}

    if unsplash_access_key and unsplash_app_name:
        @mcp.tool(structured_output=True, meta=auth_meta("record_unsplash_hero_use"),
                  annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                              idempotentHint=False, openWorldHint=True))
        async def record_unsplash_hero_use(request: UnsplashUse) -> dict[str, Any]:
            """Record one expressly confirmed use of an Unsplash photo and return its attribution and image link."""
            def record() -> dict:
                with httpx.Client(trust_env=False) as http:
                    return record_unsplash_use(http, request, unsplash_access_key, unsplash_app_name)

            try:
                return await anyio.to_thread.run_sync(record)
            except DeliveryError as exc:
                return {"status": "stock_usage_unconfirmed", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("prepare_blog_media"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def prepare_blog_media(plan: MediaPlan) -> dict[str, Any]:
        """Preview the exact hero or audio payload, approved call count and pricing information without a provider request."""
        try:
            details = preview_media(plan)
            if media_key:
                details["daily_call_limit"] = media_daily_call_limit
            return details
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    if media_key:
        @mcp.tool(structured_output=True, meta=auth_meta("generate_blog_media"),
                  annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True))
        def generate_blog_media(
            plan: MediaPlan, approval: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")], ctx: Context,
        ) -> dict[str, Any]:
            """Start previously user-approved Gemini generation. The request may incur charges."""
            return state.start_media(plan, approval, tool_owner(ctx), media_key)

    if media_key and attachments:
        @mcp.tool(structured_output=True, meta={
            **(auth_meta("inspect_blog_media_reference") or {}), "openai/fileParams": ["reference_file"],
        }, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def inspect_blog_media_reference(reference_file: HostFile) -> dict[str, Any]:
            """Identify the exact attached image for a proposed edit without sending it to Gemini."""
            try:
                data = await anyio.to_thread.run_sync(attachments.fetch, reference_file, MAX_HERO)
                return await anyio.to_thread.run_sync(inspect_media_reference, data)
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("generate_blog_media_with_reference") or {}), "openai/fileParams": ["reference_file"],
        }, annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True))
        async def generate_blog_media_with_reference(
            plan: HeroPlan, approval: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")],
            reference_file: HostFile, ctx: Context,
        ) -> dict[str, Any]:
            """Generate an approved edit with the exact attached reference image."""
            try:
                approve_media(plan, approval)
                if not plan.reference_sha256:
                    raise DeliveryError("Prepare the edit plan with its reference image digest.")
                data = await anyio.to_thread.run_sync(attachments.fetch, reference_file, MAX_HERO)
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}
            return await anyio.to_thread.run_sync(state.start_media, plan, approval, tool_owner(ctx), media_key, data)

    def submit_with_media_hero(
        markdown: str, slug: str, media_job_id: str, media_job_token: str, hero_license: str,
        owner: str, idempotency_key: str | None, *, review_baseline: DeliveryJobRef | None = None,
        repair_of: tuple[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            revision = sha256(markdown.encode("utf-8"))
        except UnicodeEncodeError:
            return {"status": "input_error", "message": "Supply valid UTF-8 Markdown."}
        request_hash = None
        conflict = None
        if idempotency_key is not None:
            fields = [
                "generated-hero", revision, slug, media_job_id, media_job_token, hero_license,
                review_baseline.model_dump() if review_baseline else None,
            ]
            if repair_of is not None:
                fields.append(repair_of)
            request_hash = token_digest(json.dumps(fields))
            retry = state.retry_info(idempotency_key, owner, request_hash)
            outcome = state.store.find_retry(owner, retry)
            if outcome is not None:
                prior = state.retry_response(outcome, retry, owner)
                if outcome[0] == "replayed" or repair_of is not None:
                    return prior
                conflict = prior
        job = state.store.lookup(media_job_id, media_job_token, owner=owner, include_archive=True)
        if job is None or job.report["status"] != "media_ready" or job.archive is None:
            return conflict or {"status": "not_found"}
        try:
            encoded, credit = load_media_hero(job.archive, revision)
            draft = DeliveryInput(slug=slug, markdown=markdown, hero_base64=encoded,
                                  hero_credit=credit, hero_license=hero_license)
        except ValueError as exc:
            return conflict or {"status": "input_error", "message": str(exc)}
        if conflict is not None and idempotency_key is not None:
            # Earlier releases fingerprinted the resolved image and credit like an inline submission.
            legacy_retry = state.delivery_retry(draft, idempotency_key, owner, baseline=review_baseline)
            legacy_outcome = state.store.find_retry(owner, legacy_retry)
            if legacy_outcome is not None and legacy_outcome[0] == "replayed":
                return state.retry_response(legacy_outcome, legacy_retry, owner)
            return conflict
        return state.start(draft, idempotency_key, owner, repair_of, baseline=review_baseline,
                           request_hash=request_hash)

    @mcp.tool(structured_output=True, meta=auth_meta("start_delivery_with_media_hero"),
              annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
    def start_delivery_with_media_hero(
        markdown: Annotated[str, Field(min_length=1, max_length=MAX_MARKDOWN)],
        slug: Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=96)],
        media_job_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")],
        media_job_token: Annotated[str, Field(min_length=1, max_length=100)],
        hero_license: Annotated[str, Field(min_length=1, max_length=240)],
        ctx: Context,
        idempotency_key: Annotated[str, Field(min_length=16, max_length=128)] | None = None,
        review_baseline: DeliveryJobRef | None = None,
    ) -> dict[str, Any]:
        """Verify a Markdown revision with its generated hero and an optional original review for rewrites."""
        return submit_with_media_hero(markdown, slug, media_job_id, media_job_token, hero_license,
                                      tool_owner(ctx), idempotency_key, review_baseline=review_baseline)

    @mcp.tool(structured_output=True, meta=auth_meta("repair_delivery_with_media_hero"),
              annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
    def repair_delivery_with_media_hero(
        markdown: Annotated[str, Field(min_length=1, max_length=MAX_MARKDOWN)],
        slug: Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=96)],
        media_job_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")],
        media_job_token: Annotated[str, Field(min_length=1, max_length=100)],
        hero_license: Annotated[str, Field(min_length=1, max_length=240)],
        previous_delivery: DeliveryJobRef,
        ctx: Context,
        idempotency_key: Annotated[str, Field(min_length=16, max_length=128)] | None = None,
    ) -> dict[str, Any]:
        """Repair the latest blocked or interrupted delivery with a generated hero approved for this Markdown."""
        return submit_with_media_hero(markdown, slug, media_job_id, media_job_token, hero_license,
                                      tool_owner(ctx), idempotency_key, repair_of=previous_delivery.credentials())

    @mcp.tool(structured_output=True, meta=auth_meta("render_blog_chart"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def render_blog_chart(chart: ChartRequest) -> dict[str, Any]:
        """Generate an accessible HTML or MDX chart from attributed structured data."""
        try:
            return export_chart(chart)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("export_google_performance_report"),
              annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    async def export_google_performance_report(
        report: PerformanceReport, ctx: Context,
        idempotency_key: Annotated[str, Field(min_length=16, max_length=128)] | None = None,
    ) -> dict[str, Any]:
        """Create a private HTML and optional PDF report from supplied Google results without calling Google."""
        return await anyio.to_thread.run_sync(state.start_performance_report, report, tool_owner(ctx), idempotency_key)

    @mcp.tool(structured_output=True, meta=auth_meta("prepare_google_indexing_notification"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def prepare_google_indexing_notification(plan: IndexingPlan) -> dict[str, Any]:
        """Prepare an offline indexing notification plan for review for an eligible job or live event."""
        try:
            return preview_indexing(plan)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("inspect_notebook_sources"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def inspect_notebook_sources(export: NotebookExport) -> dict[str, Any]:
        """Map supplied notebook findings to underlying sources and flag gaps in citation lineage."""
        try:
            return inspect_notebook_export(export)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("find_notebook_evidence"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def find_notebook_evidence(
        export: NotebookExport,
        question: NotebookQuestion,
        limit: Annotated[int, Field(ge=1, le=MAX_PASSAGE_RESULTS)] = 6,
    ) -> dict[str, Any]:
        """Find traceable passages relevant to a question in a supplied notebook export."""
        try:
            return find_notebook_passages(export, question, limit)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    if pagespeed_key or crux_key or youtube_key or language_key:
        def google_public_report(query, request, key: str) -> dict[str, Any]:
            try:
                with httpx.Client(trust_env=False) as client:
                    return query(client, request, key)
            except GoogleReportError as exc:
                return {"status": exc.status, "message": str(exc)}

    if pagespeed_key:
        @mcp.tool(structured_output=True, meta=auth_meta("measure_pagespeed"),
                  annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def measure_pagespeed(request: PageSpeedRequest) -> dict[str, Any]:
            """Run one Lighthouse PageSpeed lab measurement on a public page."""
            return await anyio.to_thread.run_sync(google_public_report, pagespeed, request, pagespeed_key)

    if crux_key:
        @mcp.tool(structured_output=True, meta=auth_meta("read_crux"),
                  annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def read_crux(request: CruxRequest) -> dict[str, Any]:
            """Read CrUX real-user field data for the selected page or origin, optionally over time."""
            return await anyio.to_thread.run_sync(google_public_report, crux, request, crux_key)

    if youtube_key:
        @mcp.tool(structured_output=True, meta=auth_meta("search_youtube_sources"),
                  annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def search_youtube_sources(request: YoutubeSearchRequest) -> dict[str, Any]:
            """Find public YouTube sources by title and description using one search quota call."""
            return await anyio.to_thread.run_sync(google_public_report, youtube_search, request, youtube_key)

    if language_key:
        @mcp.tool(structured_output=True, meta=auth_meta("analyze_google_entities"),
                  annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def analyze_google_entities(request: EntityRequest) -> dict[str, Any]:
            """Send one explicitly approved text to Google Cloud Language for billable entity analysis."""
            return await anyio.to_thread.run_sync(google_public_report, analyze_entities, request, language_key)

    @mcp.tool(structured_output=True, meta=auth_meta("view_google_quotas"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def view_google_quotas(request: QuotaView | None = None) -> dict[str, Any]:
        """Read published Google quota references and summarize counters in a supplied GA4 report offline."""
        return quota_view(request or QuotaView())

    if google_grants:
        def google_report(owner: str, provider: Provider, query, request) -> dict[str, Any]:
            try:
                token = google_grants.token(owner, provider)
                with httpx.Client(trust_env=False) as client:
                    return query(client, request, token)
            except GoogleReportError as exc:
                if exc.status == "google_reauthorization_required":
                    google_grants.invalidate(owner, provider)
                return {"status": exc.status, "message": str(exc)}

        @mcp.tool(structured_output=True, meta=auth_meta("read_search_console_report"),
                  annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def read_search_console_report(request: SearchReportRequest, ctx: Context) -> dict[str, Any]:
            """Read one bounded Search Console page report for the authenticated user's Google grant."""
            return await anyio.to_thread.run_sync(google_report, tool_owner(ctx), "search-console", search_report, request)

        @mcp.tool(structured_output=True, meta=auth_meta("read_ga4_report"),
                  annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def read_ga4_report(request: GA4ReportRequest, ctx: Context) -> dict[str, Any]:
            """Read one bounded GA4 landing-page session report for the authenticated user's Google grant."""
            return await anyio.to_thread.run_sync(google_report, tool_owner(ctx), "ga4", ga4_report, request)

        @mcp.tool(structured_output=True, meta=auth_meta("inspect_google_index"),
                  annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def inspect_google_index(request: InspectURLRequest, ctx: Context) -> dict[str, Any]:
            """Read Google's indexed-version information for one URL in the user's Search Console property."""
            return await anyio.to_thread.run_sync(
                google_report, tool_owner(ctx), "search-console", inspect_indexed_url, request,
            )

        if enable_ads_keyword_ideas:
            @mcp.tool(structured_output=True, meta=auth_meta("read_google_keyword_ideas"),
                      annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
            async def read_google_keyword_ideas(request: KeywordRequest, ctx: Context) -> dict[str, Any]:
                """Read historical estimates from Keyword Planner using an individually enrolled Google Ads grant."""
                query = partial(keyword_ideas, developer_token=ads_developer_token)
                return await anyio.to_thread.run_sync(google_report, tool_owner(ctx), "google-ads", query, request)

            @mcp.tool(structured_output=True, meta=auth_meta("read_google_keyword_history"),
                      annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
            async def read_google_keyword_history(request: KeywordHistoryRequest, ctx: Context) -> dict[str, Any]:
                """Read estimated search volumes for the approved keyword list using the caller's Google Ads grant."""
                query = partial(keyword_history, developer_token=ads_developer_token)
                return await anyio.to_thread.run_sync(google_report, tool_owner(ctx), "google-ads", query, request)

        if enable_notebook_read:
            @mcp.tool(structured_output=True, meta=auth_meta("read_gemini_notebook"),
                      annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
            async def read_gemini_notebook(request: NotebookRequest, ctx: Context) -> dict[str, Any]:
                """Read approved source metadata from one authorized Gemini Notebook for business resource."""
                return await anyio.to_thread.run_sync(
                    google_report, tool_owner(ctx), "gemini-notebook", read_notebook, request,
                )

        if notebook_personal_quota_project is not None:
            @mcp.tool(structured_output=True, meta=auth_meta("list_gemini_notebooks_personal"),
                      annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
            async def list_gemini_notebooks_personal(request: PersonalNotebookListRequest, ctx: Context) -> dict[str, Any]:
                """List one page of personal Gemini Notebook IDs and titles using the caller's read-only grant."""
                query = partial(list_personal_notebooks, quota_project=notebook_personal_quota_project)
                return await anyio.to_thread.run_sync(
                    google_report, tool_owner(ctx), "gemini-notebook-personal", query, request,
                )

            @mcp.tool(structured_output=True, meta=auth_meta("read_gemini_notebook_personal_sources"),
                      annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
            async def read_gemini_notebook_personal_sources(request: PersonalNotebookRequest, ctx: Context) -> dict[str, Any]:
                """List one page of source metadata or read one source in an authorized personal Gemini Notebook."""
                query = partial(read_personal_notebook_sources, quota_project=notebook_personal_quota_project)
                return await anyio.to_thread.run_sync(
                    google_report, tool_owner(ctx), "gemini-notebook-personal", query, request,
                )

    @mcp.tool(structured_output=True, meta=auth_meta("analyze_draft"), annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    async def analyze_draft(markdown: Annotated[str, Field(min_length=1, max_length=MAX_MARKDOWN)]) -> dict[str, Any]:
        """Run the deterministic upstream analyzer on supplied Markdown."""
        return await anyio.to_thread.run_sync(analyze, markdown)

    @mcp.tool(structured_output=True, meta=auth_meta("learn_blog_voice"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    async def learn_blog_voice(
        samples: Annotated[list[VoiceSample], Field(min_length=1, max_length=MAX_POSTS)],
    ) -> dict[str, Any]:
        """Measure style in authorized representative Markdown samples without saving a profile."""
        try:
            return await anyio.to_thread.run_sync(learn_voice, samples)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("schedule_editorial_calendar"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def schedule_editorial_calendar(request: CalendarRequest) -> dict[str, Any]:
        """Assign approved editorial backlog items to dates while honoring capacity and prerequisites."""
        try:
            return schedule(request)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("inspect_topic_cluster"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def inspect_topic_cluster(
        plan: ClusterPlan,
        checkpoint: Checkpoint | None = None,
        saved_drafts: Annotated[dict[PostID, Annotated[str, Field(min_length=1, max_length=MAX_MARKDOWN)]],
                                Field(min_length=1, max_length=MAX_CLUSTER_FILES)] | None = None,
    ) -> dict[str, Any]:
        """Inspect the cluster and optionally check saved draft digests and planned links."""
        try:
            if saved_drafts is not None:
                if checkpoint is None:
                    raise DeliveryError("Supply the checkpoint that records the drafts.")
                return check_cluster_drafts(plan, checkpoint, saved_drafts)
            return cluster_status(plan, checkpoint)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("render_topic_cluster_map"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def render_topic_cluster_map(plan: ClusterPlan) -> dict[str, Any]:
        """Generate a standalone SVG map from a validated hub-and-spoke article plan."""
        try:
            return {"filename": "cluster-map.svg", "svg": cluster_map(plan)}
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("reconcile_topic_cluster"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def reconcile_topic_cluster(plan: ClusterPlan, revised_plan: ClusterPlan, checkpoint: Checkpoint) -> dict[str, Any]:
        """Carry an unchanged prefix of draft records into an approved plan revision and list what needs review."""
        try:
            return reconcile_checkpoint(plan, revised_plan, checkpoint)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("pause_topic_cluster"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def pause_topic_cluster(plan: ClusterPlan, pause: BatchPause, checkpoint: Checkpoint | None = None) -> dict[str, Any]:
        """Record a failure or interruption for the next article in a portable cluster checkpoint."""
        try:
            return pause_batch(plan, checkpoint, pause)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("resume_topic_cluster"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def resume_topic_cluster(plan: ClusterPlan, checkpoint: Checkpoint, post_id: PostID) -> dict[str, Any]:
        """Clear the recorded pause after the user reviews it and approves retrying that article."""
        try:
            return resume_batch(plan, checkpoint, post_id)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("record_cluster_draft"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def record_cluster_draft(
        plan: ClusterPlan,
        post_id: PostID,
        markdown: Annotated[str, Field(min_length=1, max_length=MAX_MARKDOWN)],
        checkpoint: Checkpoint | None = None,
        public_url: Annotated[str, Field(max_length=2048)] | None = None,
        expected_previous_sha256: Digest | None = None,
    ) -> dict[str, Any]:
        """Record a finished draft or an approved revision of an existing draft with its previous digest."""
        try:
            return record_draft(plan, checkpoint, post_id, markdown, public_url,
                                expected_previous_sha256=expected_previous_sha256)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("inspect_blog_inventory"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def inspect_blog_inventory(inventory: Inventory) -> dict[str, Any]:
        """Measure supplied internal links and identify search overlap candidates without crawling."""
        try:
            return inspect_inventory(inventory)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("import_blog_sitemap"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def import_blog_sitemap(
        origin: Annotated[str, Field(min_length=1, max_length=2048)],
        sitemap_xml: Annotated[str, Field(min_length=1, max_length=MAX_SITEMAP_BYTES)],
    ) -> dict[str, Any]:
        """Import supplied sitemap XML into an incomplete site inventory without visiting any listed URLs."""
        try:
            return import_sitemap(origin, sitemap_xml)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("inspect_blog_link_snapshots"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def inspect_blog_link_snapshots(
        inventory: Inventory,
        snapshots: Annotated[list[PageSnapshot], Field(min_length=1, max_length=MAX_SNAPSHOTS)],
    ) -> dict[str, Any]:
        """Observe internal links from supplied HTML snapshots and update the returned inventory."""
        try:
            return add_snapshot_links(inventory, snapshots)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    if audit_hosts:
        site_reader = ApprovedSiteReader(audit_hosts)

        @mcp.tool(structured_output=True, meta=auth_meta("inspect_approved_blog_pages"),
                  annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def inspect_approved_blog_pages(
            inventory: Inventory,
            approved_urls: Annotated[list[Annotated[str, Field(min_length=1, max_length=2048)]],
                                     Field(min_length=1, max_length=MAX_APPROVED_PAGES)],
        ) -> dict[str, Any]:
            """Read only the explicitly approved inventory URLs, respecting the site's robots policy."""
            try:
                return await anyio.to_thread.run_sync(site_reader.inspect, inventory, approved_urls)
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("compare_search_exports"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def compare_search_exports(
        origin: Annotated[str, Field(min_length=1, max_length=2048)],
        current: SearchExport,
        previous: SearchExport,
        metric: Literal["clicks", "impressions"] = "clicks",
        threshold: Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)] = 0.20,
    ) -> dict[str, Any]:
        """Measure decline between comparable page totals supplied from two Search Console exports."""
        try:
            return compare_exports(origin, current, previous, metric, threshold)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("summarize_blog_discourse"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def summarize_blog_discourse(request: DiscourseRequest) -> dict[str, Any]:
        """Group dated, supplied public observations into Markdown and JSON discourse briefs."""
        return summarize(request)

    @mcp.tool(structured_output=True, meta=auth_meta("inspect_translation_group"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def inspect_translation_group(
        group: TranslationGroup,
        snapshots: Annotated[list[PageSnapshot], Field(min_length=1, max_length=MAX_SNAPSHOTS)] | None = None,
    ) -> dict[str, Any]:
        """Check canonicals and hreflang from supplied observations or saved HTML heads. No network requests."""
        try:
            return inspect_group(group, snapshots)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("check_translation_parity"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def check_translation_parity(
        source: Annotated[str, Field(min_length=1, max_length=MAX_MARKDOWN)],
        translated: Annotated[str, Field(min_length=1, max_length=MAX_MARKDOWN)],
        approved_link_replacements: Annotated[dict[str, str], Field(max_length=250)] | None = None,
    ) -> dict[str, Any]:
        """Compare Markdown structure, chart and reference parity, frontmatter keys and nested JSON-LD."""
        try:
            return audit_translation(source, translated, approved_link_replacements or {})
        except (DeliveryError, ValueError) as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("inspect_translation_sitemaps"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def inspect_translation_sitemaps(
        group: TranslationGroup,
        sitemaps: Annotated[list[Annotated[str, Field(min_length=1, max_length=MAX_SITEMAP_BYTES)]],
                            Field(min_length=1, max_length=MAX_LOCALE_SITEMAPS)],
    ) -> dict[str, Any]:
        """Check hreflang links in supplied XML URL sets without opening listed pages."""
        try:
            return inspect_locale_sitemaps(group, sitemaps)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("inspect_translation_coverage"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def inspect_translation_coverage(inventory: LocaleCoverage) -> dict[str, Any]:
        """Summarize expected translations across supplied groups and distinguish pending URLs from absences."""
        try:
            return inspect_coverage(inventory)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("inspect_blog_taxonomy"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def inspect_blog_taxonomy(inventory: TaxonomyInventory) -> dict[str, Any]:
        """Measure term usage and flag duplicate candidates in an uploaded inventory."""
        try:
            return inspect_taxonomy(inventory)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("format_blog_platform_draft"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def format_blog_platform_draft(platform: Platform, draft: PlatformDraft) -> dict[str, Any]:
        """Prepare a local platform file or CMS draft payload without writing to any site."""
        try:
            return format_platform(platform, draft)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("export_blog_platform_draft"),
              annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                          idempotentHint=False, openWorldHint=False))
    async def export_blog_platform_draft(
        platform: Platform, draft: PlatformDraft, ctx: Context,
        idempotency_key: Annotated[str, Field(min_length=16, max_length=128)] | None = None,
    ) -> dict[str, Any]:
        """Store a private ZIP with an offline platform draft and its review metadata."""
        owner = tool_owner(ctx)
        retry = state.platform_draft_retry(idempotency_key, owner, [platform, draft.model_dump(mode="json")])
        return await anyio.to_thread.run_sync(state.save_platform_draft, platform, draft, owner, retry)

    @mcp.tool(structured_output=True, meta=auth_meta("inspect_analytics_export"),
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def inspect_analytics_export(
        origin: Annotated[str, Field(min_length=1, max_length=2048)],
        provider: AnalyticsProvider,
        file_format: AnalyticsFormat,
        export_text: Annotated[str, Field(min_length=1, max_length=MAX_EXPORT_LENGTH)],
        offset: Annotated[int, Field(ge=0, le=5000)] = 0,
        limit: Annotated[int, Field(ge=1, le=200)] = 50,
    ) -> dict[str, Any]:
        """Normalize uploaded or pasted analytics exports, returning totals and one page of rows."""
        try:
            return export_page(origin, provider, file_format, export_text, offset, limit)
        except DeliveryError as exc:
            return {"status": "input_error", "message": str(exc)}

    @mcp.tool(structured_output=True, meta=auth_meta("start_delivery"), annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                          idempotentHint=False, openWorldHint=True))
    def start_delivery(
        request: DeliveryInput,
        ctx: Context,
        idempotency_key: Annotated[str, Field(min_length=16, max_length=128)] | None = None,
        review_baseline: DeliveryJobRef | None = None,
    ) -> dict[str, Any]:
        """Start delivery. For an approved rewrite, supply the verified original as review_baseline."""
        return state.start(request, idempotency_key, tool_owner(ctx), baseline=review_baseline)

    @mcp.tool(structured_output=True, meta=auth_meta("repair_delivery"),
              annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                          idempotentHint=False, openWorldHint=True))
    def repair_delivery(
        request: DeliveryInput,
        previous_job_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")],
        previous_job_token: Annotated[str, Field(min_length=1, max_length=100)],
        ctx: Context,
        idempotency_key: Annotated[str, Field(min_length=16, max_length=128)] | None = None,
    ) -> dict[str, Any]:
        """Verify a corrected draft or retry an interrupted job in the same draft history."""
        return state.start(request, idempotency_key, tool_owner(ctx), (previous_job_id, previous_job_token))

    if attachments:
        @mcp.tool(structured_output=True, meta={
            **(auth_meta("export_blog_platform_draft_file") or {}), "openai/fileParams": ["markdown_file"],
        }, annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
        async def export_blog_platform_draft_file(
            platform: Platform,
            metadata: PlatformDraftMetadata,
            markdown_file: HostFile,
            ctx: Context,
            expected_source_sha256: Digest | None = None,
            idempotency_key: Annotated[str, Field(min_length=16, max_length=128)] | None = None,
        ) -> dict[str, Any]:
            """Export an attached Markdown draft with approved destination fields and source SHA-256."""
            owner = tool_owner(ctx)

            def export_file() -> dict[str, Any]:
                # The host file ID is stable across refreshed signed download URLs.
                retry = state.platform_draft_retry(idempotency_key, owner, [
                    "attachment", platform, metadata.model_dump(mode="json"), markdown_file.file_id, expected_source_sha256,
                ])
                if retry is not None:
                    previous = state.store.find_retry(owner, retry)
                    if previous is not None:
                        return state.retry_response(previous, retry, owner)
                source = attachments.fetch(markdown_file, MAX_MARKDOWN)
                draft, provenance = platform_draft_from_attachment(source, metadata, expected_source_sha256)
                return state.save_platform_draft(platform, draft, owner, retry, provenance)

            try:
                return await anyio.to_thread.run_sync(export_file)
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("inspect_topic_cluster_files") or {}), "openai/fileParams": ["markdown_files"],
        }, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def inspect_topic_cluster_files(
            plan: ClusterPlan,
            checkpoint: Checkpoint,
            markdown_files: Annotated[list[HostFile], Field(min_length=1, max_length=MAX_CLUSTER_FILES)],
            post_ids_by_file_id: Annotated[dict[str, PostID], Field(min_length=1, max_length=MAX_CLUSTER_FILES)],
        ) -> dict[str, Any]:
            """Check attached draft digests and planned links. Map each file ID to its confirmed post ID."""
            def inspect_files() -> dict[str, Any]:
                ids = {file.file_id for file in markdown_files}
                if len(ids) != len(markdown_files) or ids != post_ids_by_file_id.keys():
                    raise DeliveryError("Supply one post ID for each distinct attached Markdown file ID.")
                posts = set(post_ids_by_file_id.values())
                status = cluster_status(plan, checkpoint)
                if len(posts) != len(ids) or not posts <= {item["post_id"] for item in status["order"]}:
                    raise DeliveryError("Each attachment must map to a distinct post ID in the plan.")
                remaining = MAX_CLUSTER_TOTAL_BYTES
                markdowns = {}
                for file in markdown_files:
                    if not remaining:
                        raise DeliveryError("Supply at most 1 MiB of attached cluster drafts in total.")
                    content = attachments.fetch(file, min(remaining, MAX_MARKDOWN))
                    remaining -= len(content)
                    markdowns[post_ids_by_file_id[file.file_id]] = content.decode("utf-8")
                return check_cluster_drafts(plan, checkpoint, markdowns)

            try:
                return await anyio.to_thread.run_sync(inspect_files)
            except UnicodeDecodeError:
                return {"status": "input_error", "message": "Upload the drafts as UTF-8 Markdown."}
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("record_cluster_draft_file") or {}), "openai/fileParams": ["markdown_file"],
        }, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def record_cluster_draft_file(
            plan: ClusterPlan,
            post_id: PostID,
            markdown_file: HostFile,
            checkpoint: Checkpoint | None = None,
            public_url: Annotated[str, Field(max_length=2048)] | None = None,
            expected_previous_sha256: Digest | None = None,
        ) -> dict[str, Any]:
            """Record an attached draft or an approved revision of a recorded draft with its previous digest."""
            def record_file() -> dict[str, Any]:
                guard_cluster_pause(checkpoint, post_id)
                content = attachments.fetch(markdown_file, MAX_MARKDOWN)
                return record_draft(plan, checkpoint, post_id, content.decode("utf-8"), public_url,
                                    expected_previous_sha256=expected_previous_sha256)

            try:
                return await anyio.to_thread.run_sync(record_file)
            except UnicodeDecodeError:
                return {"status": "input_error", "message": "Upload the draft as UTF-8 Markdown."}
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("inspect_translation_sitemap_files") or {}), "openai/fileParams": ["sitemap_files"],
        }, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def inspect_translation_sitemap_files(
            group: TranslationGroup,
            sitemap_files: Annotated[list[HostFile], Field(min_length=1, max_length=MAX_LOCALE_SITEMAPS)],
        ) -> dict[str, Any]:
            """Audit locale links from attached XML sitemap URL sets using the supplied group."""
            def audit_files() -> dict[str, Any]:
                if len({file.file_id for file in sitemap_files}) != len(sitemap_files):
                    raise DeliveryError("Supply distinct sitemap attachments.")
                sitemaps = [attachments.fetch(file, MAX_SITEMAP_BYTES).decode("utf-8-sig") for file in sitemap_files]
                return inspect_locale_sitemaps(group, sitemaps)

            try:
                return await anyio.to_thread.run_sync(audit_files)
            except UnicodeDecodeError:
                return {"status": "input_error", "message": "Upload the sitemaps as UTF-8 XML."}
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("inspect_translation_coverage_files") or {}), "openai/fileParams": ["markdown_files"],
        }, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def inspect_translation_coverage_files(
            markdown_files: Annotated[list[HostFile], Field(min_length=1, max_length=10)],
            expected_locales: Annotated[list[Locale], Field(min_length=1, max_length=100)],
            complete_inventory: bool = False,
        ) -> dict[str, Any]:
            """Audit translation coverage and recorded revision hashes in attached Markdown drafts."""
            def audit_files() -> dict[str, Any]:
                if len({file.file_id for file in markdown_files}) != len(markdown_files):
                    raise DeliveryError("Supply distinct Markdown attachments.")
                remaining = 1024 * 1024
                markdowns = []
                for file in markdown_files:
                    if not remaining:
                        raise DeliveryError("Supply at most 1 MiB of attached Markdown in total.")
                    content = attachments.fetch(file, min(remaining, MAX_MARKDOWN))
                    remaining -= len(content)
                    markdowns.append(content.decode("utf-8"))
                return inspect_markdown_coverage(markdowns, expected_locales, complete_inventory)

            try:
                return await anyio.to_thread.run_sync(audit_files)
            except UnicodeDecodeError:
                return {"status": "input_error", "message": "Upload the drafts as UTF-8 Markdown."}
            except ValidationError:
                return {"status": "input_error", "message": "Check the locale tags and translation group metadata."}
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("inspect_translation_group_files") or {}), "openai/fileParams": ["html_files"],
        }, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def inspect_translation_group_files(
            group: TranslationGroup,
            html_files: Annotated[list[HostFile], Field(min_length=1, max_length=MAX_SNAPSHOTS)],
            page_urls_by_file_id: Annotated[dict[str, URL], Field(min_length=1, max_length=MAX_SNAPSHOTS)],
        ) -> dict[str, Any]:
            """Audit attached UTF-8 HTML snapshots. Map each ChatGPT file ID to its confirmed locale page URL."""
            def audit_files() -> dict[str, Any]:
                ids = {file.file_id for file in html_files}
                if len(ids) != len(html_files) or ids != page_urls_by_file_id.keys():
                    raise DeliveryError("Supply one page URL for each distinct attached HTML file ID.")
                pages = match_snapshot_pages(group, [page_urls_by_file_id[file.file_id] for file in html_files])
                remaining = MAX_SNAPSHOT_TOTAL_BYTES
                snapshots = []
                for page, file in zip(pages, html_files, strict=True):
                    if not remaining:
                        raise DeliveryError("Supply at most 1 MiB of HTML snapshots in total.")
                    content = attachments.fetch(file, min(remaining, MAX_SNAPSHOT_BYTES))
                    remaining -= len(content)
                    snapshots.append(PageSnapshot(page_url=page, html=content.decode("utf-8-sig")))
                return inspect_group(group, snapshots)

            try:
                return await anyio.to_thread.run_sync(audit_files)
            except (UnicodeDecodeError, ValidationError):
                return {"status": "input_error", "message": "Supply non-empty UTF-8 HTML snapshots."}
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("find_notebook_evidence_file") or {}), "openai/fileParams": ["export_file"],
        }, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def find_notebook_evidence_file(
            export_file: HostFile,
            question: NotebookQuestion,
            limit: Annotated[int, Field(ge=1, le=MAX_PASSAGE_RESULTS)] = 6,
        ) -> dict[str, Any]:
            """Find traceable passages in one user-attached JSON notebook export."""
            def find() -> dict:
                content = attachments.fetch(export_file, MAX_NOTEBOOK_FILE_BYTES)
                export = NotebookExport.model_validate_json(content)
                return find_notebook_passages(export, question, limit)

            try:
                return await anyio.to_thread.run_sync(find)
            except ValidationError:
                return {"status": "input_error", "message": "Upload UTF-8 JSON using the notebook export schema."}
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("inspect_blog_link_snapshot_file") or {}), "openai/fileParams": ["html_file"],
        }, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def inspect_blog_link_snapshot_file(
            inventory: Inventory,
            page_url: Annotated[str, Field(min_length=1, max_length=2048)],
            html_file: HostFile,
        ) -> dict[str, Any]:
            """Observe internal links from one attached UTF-8 HTML file for a known inventory page."""
            try:
                content = await anyio.to_thread.run_sync(attachments.fetch, html_file, MAX_SNAPSHOT_BYTES)
                snapshot = PageSnapshot(page_url=page_url, html=content.decode("utf-8"))
                return await anyio.to_thread.run_sync(add_snapshot_links, inventory, [snapshot])
            except UnicodeDecodeError:
                return {"status": "input_error", "message": "Upload the snapshot as UTF-8 HTML."}
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("import_blog_sitemap_file") or {}), "openai/fileParams": ["sitemap_file"],
        }, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def import_blog_sitemap_file(
            origin: Annotated[str, Field(min_length=1, max_length=2048)],
            sitemap_file: HostFile,
        ) -> dict[str, Any]:
            """Import a user-attached UTF-8 XML sitemap without visiting listed URLs."""
            try:
                content = await anyio.to_thread.run_sync(attachments.fetch, sitemap_file, MAX_SITEMAP_BYTES)
                return await anyio.to_thread.run_sync(import_sitemap, origin, content.decode("utf-8"))
            except UnicodeDecodeError:
                return {"status": "input_error", "message": "Upload the sitemap as UTF-8 XML."}
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("inspect_analytics_export_file") or {}), "openai/fileParams": ["export_file"],
        }, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def inspect_analytics_export_file(
            origin: Annotated[str, Field(min_length=1, max_length=2048)],
            provider: AnalyticsProvider,
            file_format: AnalyticsFormat,
            export_file: HostFile,
            offset: Annotated[int, Field(ge=0, le=5000)] = 0,
            limit: Annotated[int, Field(ge=1, le=200)] = 50,
        ) -> dict[str, Any]:
            """Normalize a user-attached UTF-8 analytics export."""
            try:
                content = await anyio.to_thread.run_sync(attachments.fetch, export_file, MAX_EXPORT_LENGTH)
                return await anyio.to_thread.run_sync(
                    export_page, origin, provider, file_format, content.decode("utf-8"), offset, limit,
                )
            except UnicodeDecodeError:
                return {"status": "input_error", "message": "Upload the analytics export as UTF-8 CSV or JSON."}
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("learn_blog_voice_from_files") or {}), "openai/fileParams": ["sample_files"],
        }, annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
        async def learn_blog_voice_from_files(
            sample_files: Annotated[list[HostFile], Field(min_length=1, max_length=MAX_POSTS)],
        ) -> dict[str, Any]:
            """Measure style from up to ten user-attached UTF-8 blog samples."""

            def measure() -> dict:
                samples = []
                remaining = MAX_CORPUS
                for index, item in enumerate(sample_files, start=1):
                    if remaining <= 0:
                        raise DeliveryError("Sample corpus exceeds 1 MiB.")
                    data = attachments.fetch(item, min(MAX_MARKDOWN, remaining))
                    remaining -= len(data)
                    try:
                        text = data.decode("utf-8")
                    except UnicodeDecodeError as exc:
                        raise DeliveryError("Upload samples as UTF-8 Markdown.") from exc
                    samples.append(VoiceSample(name=item.file_name or f"Sample {index}", markdown=text))
                return learn_voice(samples)

            try:
                return await anyio.to_thread.run_sync(measure)
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}

        async def start_from_files(markdown_file, hero_file, slug, hero_credit, hero_license,
                                   idempotency_key, owner, repair_of=None, baseline=None):
            attachment_hash = None
            if idempotency_key:
                # Host file IDs identify the immutable uploads. Signed URLs are
                # temporary credentials and can change between transport attempts.
                fields = [
                    "attached-files", markdown_file.file_id, hero_file.file_id,
                    slug, hero_credit, hero_license, repair_of,
                ]
                if baseline is not None:
                    fields.append(baseline.model_dump())
                attachment_hash = token_digest(json.dumps(fields))
                retry = state.retry_info(idempotency_key, owner, attachment_hash)
                outcome = state.store.find_retry(owner, retry)
                if outcome is not None:
                    return state.retry_response(outcome, retry, owner)
            if repair_of and state.store.lookup(*repair_of, owner=owner) is None:
                return {"status": "not_found"}
            if baseline is not None:
                original = state.store.lookup(*baseline.credentials(), owner=owner)
                if original is None:
                    return {"status": "not_found"}
                if ReviewBaseline.from_verified(original.report) is None:
                    return unavailable_baseline()
            try:
                draft = await anyio.to_thread.run_sync(
                    attachments.delivery_input, markdown_file, hero_file, slug, hero_credit, hero_license,
                )
            except DeliveryError as exc:
                return {"status": "input_error", "message": str(exc)}
            return state.start(draft, idempotency_key, owner, repair_of, request_hash=attachment_hash, baseline=baseline)

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("start_delivery_with_files") or {}), "openai/fileParams": ["markdown_file", "hero_file"],
        }, annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
        async def start_delivery_with_files(
            markdown_file: HostFile,
            hero_file: HostFile,
            slug: Annotated[str, Field(max_length=96, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")],
            hero_credit: Annotated[str, Field(min_length=1, max_length=1000)],
            hero_license: Annotated[str, Field(min_length=1, max_length=240)],
            ctx: Context,
            idempotency_key: Annotated[str, Field(min_length=16, max_length=128)] | None = None,
            review_baseline: DeliveryJobRef | None = None,
        ) -> dict[str, Any]:
            """Start delivery from attached Markdown and a credited hero. For an approved rewrite, supply the verified original."""
            return await start_from_files(markdown_file, hero_file, slug, hero_credit, hero_license,
                                          idempotency_key, tool_owner(ctx), baseline=review_baseline)

        @mcp.tool(structured_output=True, meta={
            **(auth_meta("repair_delivery_with_files") or {}), "openai/fileParams": ["markdown_file", "hero_file"],
        }, annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
        async def repair_delivery_with_files(
            markdown_file: HostFile,
            hero_file: HostFile,
            slug: Annotated[str, Field(max_length=96, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")],
            hero_credit: Annotated[str, Field(min_length=1, max_length=1000)],
            hero_license: Annotated[str, Field(min_length=1, max_length=240)],
            previous_job_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")],
            previous_job_token: Annotated[str, Field(min_length=1, max_length=100)],
            ctx: Context,
            idempotency_key: Annotated[str, Field(min_length=16, max_length=128)] | None = None,
        ) -> dict[str, Any]:
            """Verify replacement attachments for a blocked or interrupted job in the same draft history."""
            return await start_from_files(markdown_file, hero_file, slug, hero_credit, hero_license,
                                          idempotency_key, tool_owner(ctx), (previous_job_id, previous_job_token))

    @mcp.tool(structured_output=True, meta=auth_meta("get_delivery"), annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def get_delivery(ctx: Context, job_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")],
                     job_token: Annotated[str, Field(min_length=1, max_length=100)]) -> dict[str, Any]:
        """Read the state or result of a job using its private ID and token."""
        job = state.store.lookup(job_id, job_token, owner=tool_owner(ctx))
        if job is None:
            return {"status": "not_found"}
        report = dict(job.report)
        if report["status"] in DOWNLOADABLE_STATUSES:
            report["artifact_url"] = f"{origin}/artifacts/{job_id}"
        return report

    @mcp.tool(structured_output=True, meta=auth_meta("delete_delivery"), annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True,
                                          idempotentHint=True, openWorldHint=False))
    def delete_delivery(ctx: Context, job_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")],
                        job_token: Annotated[str, Field(min_length=1, max_length=100)]) -> dict[str, Any]:
        """Delete a finished delivery report and archive using its private job token."""
        return {"status": state.store.delete(job_id, job_token, owner=tool_owner(ctx))}


    def download_signature(job_id: str, expiry: int) -> str:
        message = f"artifact:{job_id}:{expiry}".encode("ascii")
        return hmac.digest(access_digest, message, "sha256").hex()

    @mcp.tool(structured_output=True, meta=auth_meta("create_download_link"), annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def create_download_link(ctx: Context, job_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")],
                             job_token: Annotated[str, Field(min_length=1, max_length=100)]) -> dict[str, Any]:
        """Get a short-lived browser download link for a completed artifact you own."""
        job = state.store.lookup(job_id, job_token, owner=tool_owner(ctx))
        if job is None or job.report["status"] not in DOWNLOADABLE_STATUSES or job.expires_at is None:
            return {"status": "not_found"}
        expiry = int(min(time.time() + DOWNLOAD_TTL, job.expires_at))
        if expiry <= time.time():
            return {"status": "not_found"}
        signature = download_signature(job_id, expiry)
        return {
            "status": "ready",
            "download_url": f"{origin}/artifacts/{job_id}?expires={expiry}&signature={signature}",
            "expires_at": datetime.fromtimestamp(expiry, timezone.utc).isoformat(),
        }

    @mcp.custom_route("/artifacts/{job_id}", methods=["GET"])
    async def get_artifact(request: Request) -> Response:
        job_id = request.path_params["job_id"]
        signature = request.query_params.get("signature", "")
        expiry_value = request.query_params.get("expires", "")
        if re.fullmatch(r"[a-f0-9]{32}", job_id) and re.fullmatch(r"[0-9]{1,12}", expiry_value):
            expiry = int(expiry_value)
            valid = expiry > time.time() and bool(re.fullmatch(r"[a-f0-9]{64}", signature))
            if valid and hmac.compare_digest(signature, download_signature(job_id, expiry)):
                job = state.store.lookup_signed_artifact(job_id)
            else:
                job = None
        else:
            authorization = request.headers.get("authorization")
            if verifier:
                identity = await anyio.to_thread.run_sync(verifier.verify, bearer(authorization))
                job_token = request.headers.get("X-Blog-Job-Token", "")
                job = (state.store.lookup(job_id, job_token, owner=identity.owner, include_archive=True)
                       if identity and READ_SCOPE in identity.scopes else None)
            elif len(principals) == 1:
                job = state.store.lookup(job_id, bearer(authorization), include_archive=True)
            else:
                owner = principal(authorization)
                job_token = request.headers.get("X-Blog-Job-Token", "")
                job = state.store.lookup(job_id, job_token, owner=owner, include_archive=True) if owner else None
        if not job or job.report["status"] not in DOWNLOADABLE_STATUSES or job.archive is None:
            return Response(status_code=404, headers=NO_STORE)
        filename = {"media_ready": "blog-media.zip", "performance_report_ready": "google-performance.zip",
                    "platform_draft_ready": "blog-platform-draft.zip"}.get(
            job.report["status"], "blog-delivery.zip",
        )
        return Response(job.archive, media_type="application/zip", headers={
            **NO_STORE, "Content-Disposition": f'attachment; filename="{filename}"',
        })

    @mcp.custom_route("/metrics", methods=["GET"])
    async def get_metrics(request: Request) -> Response:
        counts = await anyio.to_thread.run_sync(state.store.counts)
        rows = ["# TYPE blog_delivery_jobs gauge"]
        rows.extend(f'blog_delivery_jobs{{status="{status}"}} {total}' for status, total in sorted(counts.items()))
        return Response("\n".join(rows) + "\n", media_type="text/plain", headers=NO_STORE)


    if oauth_config:
        @mcp.custom_route(oauth_config.metadata_path, methods=["GET"])
        async def get_oauth_metadata(request: Request) -> Response:
            return JSONResponse(oauth_config.metadata(), headers={"Cache-Control": "public, max-age=300"})

    application = mcp.streamable_http_app()

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            with state.store.server_session():
                async with anyio.create_task_group() as maintenance:
                    maintenance.start_soon(prune_delivery_jobs, state.store)
                    try:
                        await application(scope, receive, send)
                    finally:
                        maintenance.cancel_scope.cancel()
            return
        path = scope.get("path", "").rstrip("/")
        if scope["type"] == "http" and path in {"/mcp", "/metrics"}:
            request = Request(scope)
            authorization = request.headers.get("authorization")
            if verifier and path == "/mcp":
                identity = await anyio.to_thread.run_sync(verifier.verify, bearer(authorization))
                request.state.oauth_identity = identity
                if identity:
                    request.state.delivery_owner = identity.owner
            else:
                owner = principal(authorization)
                if owner is None:
                    response = Response(status_code=401, headers={**NO_STORE, "WWW-Authenticate": "Bearer"})
                    await response(scope, receive, send)
                    return
                if path == "/metrics" and owner != "local":
                    await Response(status_code=403, headers=NO_STORE)(scope, receive, send)
                    return
                request.state.delivery_owner = owner
            if path == "/mcp" and scope["method"] == "POST":
                await application(scope, mcp_upload_window(receive), send)
                return
        await application(scope, receive, send)

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--bind-host", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1",
                        help="Non-loopback binding requires OAuth and a trusted HTTPS reverse proxy.")
    parser.add_argument("--database", type=Path, default=Path(".venv/delivery-jobs.sqlite3"))
    parser.add_argument("--oauth-config", type=Path, help="Private JSON with issuer, resource and jwks_url.")
    parser.add_argument("--google-grants-dir", type=Path, help="Private directory with per-user encrypted Google grants.")
    parser.add_argument("--enable-ads-keyword-ideas", action="store_true", help="Enable Google Ads keyword ideas and history.")
    parser.add_argument("--enable-notebook-read", action="store_true", help="Enable Gemini Notebook for business source metadata.")
    parser.add_argument("--personal-notebook-quota-project", help="Enable personal Gemini Notebook source metadata using this Google Cloud project ID.")
    parser.add_argument("--enable-openverse", action="store_true", help="Enable read-only Openverse stock image search.")
    parser.add_argument("--media-daily-call-limit", type=int, default=DEFAULT_MEDIA_DAILY_CALL_LIMIT, metavar="COUNT",
                        help="Limit Gemini media calls per UTC day across callers (default: %(default)s).")
    parser.add_argument("--attachment-host", action="append", default=[],
                        help="Allow an exact HTTPS download hostname for host attachments. Repeat as needed.")
    parser.add_argument("--audit-host", action="append", default=[],
                        help="Allow an exact public HTTPS hostname for approved site inspection. Repeat as needed.")
    parser.add_argument("--user-tokens", type=Path, help="Private JSON object mapping names to local bearer tokens.")
    parser.add_argument("--review-timeout", type=int, default=120, choices=range(1, 901),
                        metavar="SECONDS", help="Time allowed for review, from 1 to 900 seconds.")
    parser.add_argument("--worker-launcher", type=Path, help="Absolute path to an operator-managed Linux worker sandbox launcher.")
    parser.add_argument("--reviewer", nargs=argparse.REMAINDER, required=True,
                        help="Trusted operator-supplied reviewer executable and arguments. Must appear last.")
    args = parser.parse_args()
    if not args.reviewer:
        parser.error("--reviewer requires a command")
    if args.media_daily_call_limit < 0:
        parser.error("--media-daily-call-limit must be a nonnegative integer")
    users = json.loads(args.user_tokens.read_text(encoding="utf-8")) if args.user_tokens else None
    if users is not None and not isinstance(users, dict):
        parser.error("--user-tokens must contain a JSON object")
    oauth = OAuthConfig(**json.loads(args.oauth_config.read_text(encoding="utf-8"))) if args.oauth_config else None
    if args.bind_host != "127.0.0.1" and oauth is None:
        parser.error("Non-loopback binding requires --oauth-config.")
    google_grants = None
    if args.google_grants_dir is not None:
        if oauth is None:
            parser.error("--google-grants-dir requires --oauth-config.")
        try:
            google_grants = GoogleGrants(args.google_grants_dir, os.environ.get("BLOG_GOOGLE_GRANT_KEY", ""))
        except (OSError, ValueError):
            parser.error("Configure a private Google grants directory and a valid BLOG_GOOGLE_GRANT_KEY.")
    if args.enable_ads_keyword_ideas and google_grants is None:
        parser.error("--enable-ads-keyword-ideas requires individually enrolled Google grants.")
    if args.enable_notebook_read and google_grants is None:
        parser.error("--enable-notebook-read requires individually enrolled Google grants.")
    if args.personal_notebook_quota_project is not None and google_grants is None:
        parser.error("--personal-notebook-quota-project requires individually enrolled Google grants.")
    app = create_app(
        tuple(args.reviewer), os.environ.get("BLOG_DELIVERY_LOCAL_TOKEN", ""),
        args.port, args.database, args.review_timeout, users, oauth, args.attachment_host, google_grants,
        pagespeed_key=os.environ.get("BLOG_PAGESPEED_API_KEY"), crux_key=os.environ.get("BLOG_CRUX_API_KEY"),
        youtube_key=os.environ.get("BLOG_YOUTUBE_API_KEY"), language_key=os.environ.get("BLOG_LANGUAGE_API_KEY"),
        enable_ads_keyword_ideas=args.enable_ads_keyword_ideas,
        ads_developer_token=os.environ.get("BLOG_ADS_DEVELOPER_TOKEN"),
        media_key=os.environ.get("BLOG_GEMINI_MEDIA_KEY"),
        enable_notebook_read=args.enable_notebook_read,
        enable_openverse=args.enable_openverse,
        unsplash_access_key=os.environ.get("BLOG_UNSPLASH_ACCESS_KEY"),
        unsplash_app_name=os.environ.get("BLOG_UNSPLASH_APP_NAME"),
        pexels_key=os.environ.get("BLOG_PEXELS_API_KEY"),
        pixabay_key=os.environ.get("BLOG_PIXABAY_API_KEY"),
        audit_hosts=args.audit_host,
        notebook_personal_quota_project=args.personal_notebook_quota_project,
        worker_launcher=args.worker_launcher,
        media_daily_call_limit=args.media_daily_call_limit,
    )
    uvicorn.run(app, host=args.bind_host, port=args.port, access_log=False, proxy_headers=False, lifespan="on")


if __name__ == "__main__":
    main()
