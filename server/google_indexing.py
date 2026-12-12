"""Prepare eligible Google indexing notifications and submit exact approved plans locally."""

import argparse
from contextlib import closing
from functools import partial
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
from typing import Annotated, Literal

from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2 import service_account
import httpx
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from requests import Session

from server.delivery_core import DeliveryError
from server.google_grants import TOKEN_URI
from server.google_performance import PublicURL
from server.google_reports import google_json


INDEXING_API = "https://indexing.googleapis.com/v3/urlNotifications"
INDEXING_SCOPE = "https://www.googleapis.com/auth/indexing"


class IndexingPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: PublicURL
    action: Literal["URL_UPDATED", "URL_DELETED"]
    revision: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    schema_markup: Annotated[str, Field(min_length=1, max_length=40_000)]
    observed_removal: Literal["404", "410", "noindex"] | None = None

    @model_validator(mode="after")
    def validate_removal(self):
        if (self.action == "URL_DELETED") != (self.observed_removal is not None):
            raise ValueError("A removal request needs evidence of a 404, 410 or noindex at the target URL.")
        return self


def _has_type(node: dict, expected: str) -> bool:
    value = node.get("@type")
    values = value if isinstance(value, list) else [value]
    return any(item in (expected, f"https://schema.org/{expected}", f"http://schema.org/{expected}") for item in values)


def _eligible_schema(markup: str) -> str:
    try:
        pending = [json.loads(markup)]
    except (ValueError, RecursionError) as exc:
        raise DeliveryError("Supply the JSON-LD for the intended page version.") from exc
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(node)
        elif isinstance(node, dict):
            if _has_type(node, "JobPosting"):
                return "JobPosting"
            if _has_type(node, "VideoObject"):
                item = node.get("publication")
                publications = item if isinstance(item, list) else [item]
                if any(isinstance(value, dict) and _has_type(value, "BroadcastEvent")
                       and value.get("isLiveBroadcast") is True for value in publications):
                    return "VideoObject with live BroadcastEvent"
            pending.extend(value for key, value in node.items() if key != "@context")
    raise DeliveryError("Google Indexing API notifications require JobPosting or a live BroadcastEvent inside VideoObject.")


def preview_indexing(plan: IndexingPlan) -> dict:
    schema = _eligible_schema(plan.schema_markup)
    content = plan.model_dump(mode="json")
    serialized = json.dumps(content, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(serialized).hexdigest()
    return {"status": "approval_required", "plan": content, "approval_sha256": digest,
            "eligibility": schema, "evidence_source": "supplied_markup"}


def approve_indexing(plan: IndexingPlan, approval: str) -> str:
    expected = preview_indexing(plan)["approval_sha256"]
    if not isinstance(approval, str) or not approval.isascii() or not hmac.compare_digest(approval, expected):
        raise DeliveryError("The approval SHA-256 does not match this exact plan.")
    return expected


def publish_indexing(client: httpx.Client, plan: IndexingPlan, approval: str, credentials: service_account.Credentials,
                     ledger: Path) -> dict:
    digest = approve_indexing(plan, approval)
    with Session() as session:
        session.trust_env = False
        credentials.refresh(partial(Request(session=session), timeout=12))
    if not credentials.token:
        raise DeliveryError("Google did not return an Indexing API token.")
    with closing(sqlite3.connect(ledger)) as database, database:
        database.execute("CREATE TABLE IF NOT EXISTS sent (digest TEXT PRIMARY KEY)")
        result = database.execute("INSERT OR IGNORE INTO sent VALUES (?)", (digest,))
        if result.rowcount != 1:
            raise DeliveryError("This plan was already attempted. Check notification status before submitting again.")
    google_json(client, "POST", f"{INDEXING_API}:publish", headers={"Authorization": f"Bearer {credentials.token}"},
                body={"url": str(plan.url), "type": plan.action})
    return {"status": "notification_received", "url": str(plan.url), "action": plan.action,
            "approval_sha256": digest}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True, help="The exact reviewed plan object.")
    parser.add_argument("--approve", required=True, help="The SHA-256 of the exact notification the operator authorizes.")
    parser.add_argument("--service-account", type=Path, required=True, help="Private Google service account configuration.")
    parser.add_argument("--ledger", type=Path, required=True, help="Private, persistent SQLite ledger of attempted plans.")
    args = parser.parse_args()
    try:
        plan = IndexingPlan.model_validate_json(args.plan.read_text(encoding="utf-8"))
        approve_indexing(plan, args.approve)
    except (ValueError, OSError):
        parser.error("Use an eligible plan file and its exact approval SHA-256.")
    try:
        config = json.loads(args.service_account.read_text(encoding="utf-8"))
        if config.get("type") != "service_account" or config.get("token_uri") != TOKEN_URI:
            raise ValueError("Invalid service account.")
        credentials = service_account.Credentials.from_service_account_info(config, scopes=[INDEXING_SCOPE])
    except (ValueError, AttributeError, KeyError, OSError, GoogleAuthError):
        parser.error("Supply a valid Google Indexing API service account configuration.")
    try:
        with httpx.Client(trust_env=False) as client:
            result = publish_indexing(client, plan, args.approve, credentials, args.ledger)
    except DeliveryError as exc:
        parser.error(str(exc))
    except (GoogleAuthError, sqlite3.Error, OSError):
        parser.error("Google authorization or the local notification ledger is unavailable.")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
