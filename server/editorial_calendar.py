"""Schedule an editorial backlog against explicit dates and dependencies."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from server.delivery_core import DeliveryError

Identifier = Annotated[str, Field(max_length=96, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")]


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    title: Annotated[str, Field(min_length=1, max_length=300)]
    kind: Literal["new", "refresh", "repurpose"]
    depends_on: Annotated[list[Identifier], Field(max_length=20)] = Field(default_factory=list)


class CalendarRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: date
    end: date
    weekdays: Annotated[list[Annotated[int, Field(strict=True, ge=1, le=7)]], Field(max_length=7)] = Field(
        default_factory=list
    )
    dates: Annotated[list[date], Field(max_length=366)] = Field(default_factory=list)
    blackouts: Annotated[list[date], Field(max_length=366)] = Field(default_factory=list)
    completed_ids: Annotated[list[Identifier], Field(max_length=200)] = Field(default_factory=list)
    candidates: Annotated[list[Candidate], Field(min_length=1, max_length=200)]


def schedule(request: CalendarRequest) -> dict:
    span = (request.end - request.start).days + 1
    if not 1 <= span <= 366:
        raise DeliveryError("Use a start and end date spanning at most 366 days.")
    if bool(request.weekdays) == bool(request.dates):
        raise DeliveryError("Supply either publishing weekdays or explicit dates.")
    if any(not request.start <= slot <= request.end for slot in request.dates):
        raise DeliveryError("Explicit publishing dates must fall inside the selected period.")

    completed = set(request.completed_ids)
    candidates = {item.id: item for item in request.candidates}
    if len(candidates) != len(request.candidates) or candidates.keys() & completed:
        raise DeliveryError("Candidate IDs must be unique and cannot also be marked completed.")
    prerequisites = {item.id: set(item.depends_on) for item in request.candidates}
    known = candidates.keys() | completed
    unknown = set().union(*prerequisites.values()) - known
    if unknown:
        raise DeliveryError(f"Unknown prerequisite IDs: {', '.join(sorted(unknown))}.")
    try:
        TopologicalSorter(prerequisites).prepare()
    except CycleError as exc:
        raise DeliveryError("The editorial backlog contains a prerequisite cycle.") from exc

    slots = set(request.dates)
    if request.weekdays:
        period = (request.start + timedelta(days=offset) for offset in range(span))
        slots.update(day for day in period if day.isoweekday() in request.weekdays)
    slots.difference_update(request.blackouts)

    queue = list(request.candidates)
    scheduled = []
    unused = []
    for slot in sorted(slots):
        index = next((i for i, item in enumerate(queue) if prerequisites[item.id] <= completed), None)
        if index is None:
            unused.append(slot.isoformat())
            continue
        item = queue.pop(index)
        scheduled.append({"date": slot.isoformat(), **item.model_dump()})
        completed.add(item.id)

    counts = Counter(row["kind"] for row in scheduled)
    return {
        "start": request.start.isoformat(), "end": request.end.isoformat(),
        "schedule": scheduled,
        "counts": {kind: counts[kind] for kind in ("new", "refresh", "repurpose")},
        "unused_dates": unused,
        "unscheduled": [
            {**item.model_dump(), "reason": "no_available_slot",
             "waiting_for": sorted(prerequisites[item.id] - completed)}
            for item in queue
        ],
    }
