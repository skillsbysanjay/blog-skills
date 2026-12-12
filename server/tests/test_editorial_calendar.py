"""Calendar scheduling tests for capacity, precedence and invalid inputs."""

import pytest

from server.delivery_core import DeliveryError
from server.editorial_calendar import CalendarRequest, schedule


def backlog(item_id, kind="new", prerequisites=None):
    return {"id": item_id, "title": item_id.title(), "kind": kind, "depends_on": prerequisites or []}


def schedule_case(**settings):
    return schedule(CalendarRequest.model_validate({
        "start": "2027-01-01", "end": "2027-01-10",
        **settings,
    }))


def test_weekdays_blackouts_and_prerequisites_override_order():
    calendar = schedule_case(weekdays=[1, 4], blackouts=["2027-01-07"], start="2027-01-01", end="2027-01-17",
                             candidates=[backlog("spoke", prerequisites=["pillar"]), backlog("pillar"),
                                         backlog("update", "refresh"), backlog("repurpose", "repurpose")])
    assert [(row["date"], row["id"]) for row in calendar["schedule"]] == [
        ("2027-01-04", "pillar"), ("2027-01-11", "spoke"), ("2027-01-14", "update"),
    ]
    assert calendar["counts"] == {"new": 2, "refresh": 1, "repurpose": 0}
    assert calendar["unscheduled"][0]["id"] == "repurpose"


def test_existing_prerequisite_and_explicit_slots_are_respected():
    calendar = schedule_case(dates=["2027-01-05", "2027-01-04", "2027-01-04"], completed_ids=["published"],
                             candidates=[backlog("spoke", prerequisites=["published"])])
    assert calendar["schedule"][0]["date"] == "2027-01-04"
    assert calendar["unused_dates"] == ["2027-01-05"]
    assert not calendar["unscheduled"]


@pytest.mark.parametrize(("settings", "message"), [
    ({"candidates": [backlog("post", prerequisites=["missing"])]}, "Unknown prerequisite"),
    ({"candidates": [backlog("one", prerequisites=["two"]), backlog("two", prerequisites=["one"])]}, "cycle"),
    ({"candidates": [backlog("post"), backlog("post")]}, "unique"),
    ({"dates": ["2027-02-01"]}, "inside the selected period"),
    ({"end": "2028-01-03"}, "at most 366 days"),
])
def test_invalid_calendar_input_is_explicit(settings, message):
    values = {"dates": ["2027-01-05"], "candidates": [backlog("post")], **settings}
    with pytest.raises(DeliveryError, match=message):
        schedule_case(**values)
