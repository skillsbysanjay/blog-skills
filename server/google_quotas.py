"""Show published provider limits and explicitly supplied GA4 counters offline."""

import json
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, model_validator

from server.google_reports import GA4Quota, GA4ReportRequest


CATALOGUE = (Path(__file__).resolve().parents[1] / "plugins/editorial-pilot/skills/blog-analytics"
             / "references/google-quotas.json")
QuotaService = Literal["search-console", "url-inspection", "ga4", "pagespeed", "crux", "youtube",
                       "natural-language", "google-ads", "indexing", "gemini-notebook", "gemini-media"]


class GA4QuotaReport(BaseModel):
    status: Literal["ok"]
    provider: Literal["ga4"]
    range: GA4ReportRequest
    quota: GA4Quota | None = None
    quota_observed_at: AwareDatetime | None = None


class QuotaView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service: QuotaService | None = None
    ga4_report: GA4QuotaReport | None = None

    @model_validator(mode="after")
    def match_snapshot_to_service(self):
        if self.ga4_report is not None and self.service not in (None, "ga4"):
            raise ValueError("Use the GA4 or all-services view for a supplied GA4 report.")
        return self


def quota_view(request: QuotaView) -> dict:
    catalogue = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    services = catalogue["services"]
    selected = {request.service: services[request.service]} if request.service else services
    result = {
        "status": "ok", "source": "published_provider_limits", "checked_on": catalogue["checked_on"],
        "services": selected, "provider_requests_made": 0,
    }
    supplied = request.ga4_report
    if supplied is not None:
        quota = supplied.quota.model_dump(exclude_none=True) if supplied.quota else {}
        counters = {name: counter for name, counter in quota.items() if counter}
        result["ga4_quota_snapshot"] = {
            "property": supplied.range.property, "source": "supplied_ga4_report", "category": "Core",
            "status": "available" if counters else "unavailable",
            "observed_at": supplied.quota_observed_at.isoformat() if supplied.quota_observed_at else None,
            "counters": counters,
        }
    return result
