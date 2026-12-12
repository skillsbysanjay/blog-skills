"""Validate chart inputs and reuse the original accessible HTML and MDX renderer."""

from importlib import import_module
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, model_validator

from server.delivery_core import DeliveryError


# The upstream skill directory retains its hyphenated on-disk name.
renderer = import_module("skills.blog-chart.scripts.generate_chart_svg")
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class ChartSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Label
    date: Label | None = None
    url: HttpUrl | None = None


class ChartValue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Label
    value: Annotated[float, Field(strict=True, ge=0, le=10**15, allow_inf_nan=False)]


class ChartSeries(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Label
    data: list[ChartValue] = Field(min_length=1, max_length=12)


class ChartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=60)]
    type: Literal["horizontal_bar", "grouped_bar", "donut", "line", "lollipop", "area", "radar"]
    title: Label
    unit: Label
    source: ChartSource
    data: list[ChartValue] | None = Field(default=None, min_length=1, max_length=12)
    series: list[ChartSeries] | None = Field(default=None, min_length=2, max_length=6)
    format: Literal["html", "mdx"] = "html"

    @model_validator(mode="after")
    def data_matches_type(self):
        if self.source.url and (self.source.url.username is not None or self.source.url.password is not None):
            raise ValueError("Use a source URL without credentials.")
        groups = self.series
        if self.type == "grouped_bar":
            if self.data or groups is None:
                raise ValueError("Grouped bar charts need named series.")
            if len({item.name for item in groups}) != len(groups):
                raise ValueError("Each chart series must have a distinct name.")
            known = {point.label for point in groups[0].data}
            if any({point.label for point in group.data} != known or len(group.data) != len(known) for group in groups):
                raise ValueError("Grouped charts require the same categories once per series.")
        else:
            if not self.data or groups is not None:
                raise ValueError("This chart type requires a single data series.")
            if len({point.label for point in self.data}) != len(self.data):
                raise ValueError("Each category or time label must be distinct.")
            if self.type == "donut" and not any(point.value for point in self.data):
                raise ValueError("A parts-of-whole chart needs a positive total.")
        return self


def export_chart(chart: ChartRequest) -> dict:
    data = chart.model_dump(mode="json", exclude={"format", "unit"}, exclude_none=True)
    data["subtitle"] = f"Units: {chart.unit}"
    data["description"] = f"{renderer.describe_data(chart.type, data)} Units: {chart.unit}."
    try:
        content = renderer.render_figure(data, chart.format)
    except renderer.ChartError as exc:
        raise DeliveryError(str(exc)) from exc
    return {
        "filename": f"{chart.id}.{chart.format}", "content": content, "source": data["source"],
        "units": chart.unit, "text_equivalent": data["description"],
        "series": data.get("series", [{"name": chart.unit, "data": data.get("data")}]),
    }
