"""Measure authorized text samples using the upstream style learner."""

from __future__ import annotations

from pathlib import Path
import tempfile
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from scripts import style_learn
from server.delivery_core import DeliveryError, MAX_MARKDOWN

MIN_POSTS = 5
MAX_POSTS = 10
MAX_CORPUS = 1024 * 1024


class VoiceSample(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=1, max_length=256)]
    markdown: Annotated[str, Field(min_length=1, max_length=MAX_MARKDOWN)]


def learn_voice(samples: list[VoiceSample]) -> dict:
    if not 1 <= len(samples) <= MAX_POSTS:
        raise DeliveryError("Provide between one and ten representative samples.")
    input_bytes = 0
    names: dict[str, str] = {}
    seen: set[bytes] = set()
    duplicate_count = 0
    with tempfile.TemporaryDirectory(prefix="blog-style-") as scratch:
        folder = Path(scratch)
        paths = []
        for index, sample in enumerate(samples, start=1):
            name = sample.name.strip()
            data = sample.markdown.encode("utf-8")
            input_bytes += len(data)
            if not name or not sample.markdown.strip() or len(data) > MAX_MARKDOWN or input_bytes > MAX_CORPUS:
                raise DeliveryError("Provide labeled, nonempty samples up to 256 KiB each and 1 MiB total.")
            if data in seen:
                duplicate_count += 1
                continue
            seen.add(data)
            path = folder / f"sample-{index:02}.md"
            path.write_bytes(data)
            paths.append(path)
            names[path.name] = name
        profile = style_learn.learn_style(paths, min_posts=MIN_POSTS)
        for sample in profile["per_post"]:
            sample["file"] = names[Path(sample["file"]).name]
        profile["sample"]["files"] = [names[Path(path).name] for path in profile["sample"]["files"]]
        profile["sample"]["warnings"] = [
            "An unreadable sample was skipped." if scratch in warning else warning
            for warning in profile["sample"]["warnings"]
        ]
    if duplicate_count:
        profile["sample"]["warnings"].append(f"Excluded {duplicate_count} identical sample(s).")
    profile["measurement"] = "upstream-style-learner"
    profile["limits"] = (
        "Describes the supplied corpus only. Readability and language pattern measures are most useful for English."
    )
    return profile
