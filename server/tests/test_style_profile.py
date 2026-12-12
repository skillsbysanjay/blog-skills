"""Check profile export and safe sample handling."""

from pathlib import Path
import json
import re

from jsonschema import Draft202012Validator
import pytest

from server.delivery_core import DeliveryError
from server.style_profile import VoiceSample, learn_voice


ROOT = Path(__file__).resolve().parents[2]


def test_upstream_persona_example_remains_importable():
    source = (ROOT / "skills/blog-persona/SKILL.md").read_text(encoding="utf-8")
    example = json.loads(re.search(r"\x60\x60\x60json\n(\{.*?\})\n\x60\x60\x60", source, re.S)[1])
    schema_path = ROOT / "plugins/editorial-pilot/skills/blog-brand/references/persona.schema.json"
    validator = Draft202012Validator(json.loads(schema_path.read_text(encoding="utf-8")))
    validator.validate({**example, "custom_note": "Retain this migration note."})
    assert not validator.is_valid({**example, "name": "../profile"})
    assert not validator.is_valid({**example, "tone_dimensions": {"formal_casual": 1.5}})


def test_learning_deduplicates_and_presents_sample_names():
    article = "# Reader task\n\nWe open with the result. Then we give a concrete example."
    result = learn_voice([
        VoiceSample(name="Original.md", markdown=article),
        VoiceSample(name="Duplicate.md", markdown=article),
    ])
    assert result["sample"]["files"] == ["Original.md"]
    assert result["sample"]["post_count"] == 1
    assert result["per_post"][0]["file"] == "Original.md"
    assert result["sentence_length"]["sentence_count"] == 2
    assert result["measurement"] == "upstream-style-learner"
    assert any("identical" in warning for warning in result["sample"]["warnings"])
    assert any("Recommended minimum" in warning for warning in result["sample"]["warnings"])


def test_rejects_whitespace_and_overlong_utf8_corpus():
    with pytest.raises(DeliveryError):
        learn_voice([VoiceSample(name="Empty", markdown=" \n")])
    with pytest.raises(DeliveryError):
        learn_voice([VoiceSample(name="Overlong", markdown="é" * 140_000)])
