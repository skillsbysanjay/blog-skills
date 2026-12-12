"""Summarize a bounded set of dated observations supplied by the caller."""

from datetime import date as Date, datetime, timezone
from typing import Annotated, Any, Literal

from pydantic import AnyHttpUrl, BaseModel, Field, StringConstraints, field_validator

from scripts.discourse_research import build_brief


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Excerpt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)]


class Observation(BaseModel):
    platform: ShortText
    url: AnyHttpUrl
    title: ShortText
    snippet: Excerpt
    date: Date | None = None
    engagement_proxy: Annotated[int, Field(ge=0, le=10**9)] | None = None

    @field_validator("url")
    @classmethod
    def public_url(cls, url: AnyHttpUrl) -> AnyHttpUrl:
        if url.username is not None or url.password is not None or len(str(url)) > 2048:
            raise ValueError("Use a URL of up to 2048 characters without credentials.")
        return url


class DiscourseRequest(BaseModel):
    topic: ShortText
    window_days: Literal[30, 90] = 30
    observations: list[Observation] = Field(max_length=100)
    decomposition: list[ShortText] = Field(default_factory=list, max_length=12)


def summarize(request: DiscourseRequest, today: Date | None = None) -> dict[str, Any]:
    today = today or datetime.now(timezone.utc).date()
    recent = {}
    excluded = dict.fromkeys(("undated", "future", "outside_window", "duplicate"), 0)
    for item in request.observations:
        url = str(item.url).split("#", 1)[0]
        if item.date is None:
            excluded["undated"] += 1
        elif item.date > today:
            excluded["future"] += 1
        elif (today - item.date).days > request.window_days:
            excluded["outside_window"] += 1
        elif url in recent:
            excluded["duplicate"] += 1
        else:
            recent[url] = {**item.model_dump(mode="json", exclude_none=True), "url": url,
                           "platform": item.platform.casefold()}

    brief = build_brief(list(recent.values()), request.topic, request.window_days, today, request.decomposition)
    return {**brief, "status": "ok" if recent else "insufficient_coverage",
            "coverage": {"supplied": len(request.observations), "excluded": excluded}}
