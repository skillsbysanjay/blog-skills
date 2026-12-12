import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import BytesIO
import json
import shutil
from threading import Barrier
import wave
from zipfile import ZipFile

import httpx
from PIL import Image
import pytest

from server.delivery_core import DeliveryError
from server.media_export import (
    AudioPlan, HeroPlan, MediaCallLimitExceeded, encode_mp3, inspect_media_reference, load_media_hero,
    preview_media, run_media,
)


def response(kind, data):
    return {"status": "completed", "steps": [{"type": "model_output", "content": [
        {"type": kind, "data": base64.b64encode(data).decode("ascii")},
    ]}]}


def test_hero_pins_the_model_checks_approval_and_zips_renderable_bytes(tmp_path):
    plan = HeroPlan(kind="hero", revision_sha256="a" * 64, prompt="An editorial reference illustration",
                    alt="An example illustration", model="gemini-3.1-flash-lite-image", rights="Operator confirmed terms")
    approval = preview_media(plan)["approval_sha256"]
    original = BytesIO()
    Image.new("RGB", (1400, 760), "#446688").save(original, "PNG")
    calls = []

    def gemini(request):
        calls.append(request)
        payload = json.loads(request.content)
        assert payload["model"] == plan.model and payload["input"] == plan.prompt
        assert request.headers["x-goog-api-key"] == "media-fixture-key"
        assert request.url.host == "generativelanguage.googleapis.com"
        return httpx.Response(200, json=response("image", original.getvalue()))

    with httpx.Client(transport=httpx.MockTransport(gemini)) as client:
        with pytest.raises(DeliveryError, match="does not match"):
            run_media(client, "media-fixture-key", plan.model_copy(update={"alt": "Changed"}),
                      approval, tmp_path / "ledger.sqlite3", "owner")
        assert not calls
        metadata, bundle = run_media(client, "media-fixture-key", plan, approval, tmp_path / "ledger.sqlite3", "owner")
        with pytest.raises(DeliveryError, match="already attempted"):
            run_media(client, "media-fixture-key", plan, approval, tmp_path / "ledger.sqlite3", "owner")
        with ZipFile(BytesIO(bundle)) as archive, Image.open(BytesIO(archive.read("hero.jpg"))) as result:
            assert result.size == (1200, 630)
            assert json.loads(archive.read("media.json")) == metadata
            data, credit = load_media_hero(bundle, plan.revision_sha256)
            assert base64.b64decode(data) == archive.read("hero.jpg") and credit == metadata["credit"]
        with pytest.raises(DeliveryError, match="different Markdown revision"):
            load_media_hero(bundle, "b" * 64)
        assert len(calls) == 1
        run_media(client, "media-fixture-key", plan, approval, tmp_path / "ledger.sqlite3", "other-owner")
        assert len(calls) == 2


def test_audio_preserves_approved_transcript_and_voice_roles(tmp_path):
    plan = AudioPlan(kind="audio", revision_sha256="a" * 64, mode="dialogue",
                     transcript="Speaker1: An opening.\nSpeaker2: An answer.", model="flash38",
                     voice="Kore", second_voice="Puck")
    approved = preview_media(plan)
    assert approved["provider_calls"] == 1
    wav = BytesIO()
    with wave.open(wav, "wb") as output:
        output.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        output.writeframes(b"\x00\x00" * 2400)

    def gemini(request):
        payload = json.loads(request.content)
        assert payload["generation_config"]["speech_config"]["speakers"] == [
            {"speaker": "Speaker1", "voice": "Kore"}, {"speaker": "Speaker2", "voice": "Puck"},
        ]
        text = payload["input"][0]["content"]
        assert text[0]["text"] == "An opening." and text[1]["annotations"][0]["speaker"] == "Speaker2"
        return httpx.Response(200, json=response("audio", wav.getvalue()))

    with httpx.Client(transport=httpx.MockTransport(gemini)) as client:
        meta, bundle = run_media(client, "media-fixture-key", plan, approved["approval_sha256"],
                                 tmp_path / "ledger.sqlite3", "owner")
    with ZipFile(BytesIO(bundle)) as archive:
        assert archive.read("transcript.txt").decode().rstrip() == plan.transcript
        with wave.open(BytesIO(archive.read("narration.wav")), "rb") as audio:
            assert audio.getnframes() == 2400
    assert meta["duration_seconds"] == .1 and meta["revision_sha256"] == plan.revision_sha256


def test_failed_paid_request_is_recorded_without_automatic_retry(tmp_path):
    plan = HeroPlan(kind="hero", revision_sha256="b" * 64, prompt="A header image", alt="A header",
                    model="gemini-nano-banana-2.1")
    approval = preview_media(plan)["approval_sha256"]
    requests = []

    def gemini(request):
        requests.append(request)
        return httpx.Response(429, json={"message": "Provider-specific quota failure"})

    with httpx.Client(transport=httpx.MockTransport(gemini)) as client:
        with pytest.raises(DeliveryError, match="quota"):
            run_media(client, "media-fixture-key", plan, approval, tmp_path / "ledger.sqlite3", "owner")
        with pytest.raises(DeliveryError, match="already attempted"):
            run_media(client, "media-fixture-key", plan, approval, tmp_path / "ledger.sqlite3", "owner")
    assert len(requests) == 1


def test_daily_limit_charges_the_whole_plan_and_reopens_at_utc_midnight(tmp_path, monkeypatch):
    class FixtureClock(datetime):
        day = 12

        @classmethod
        def now(cls, tz):
            return cls(2026, 12, cls.day, 23, 59, tzinfo=tz)

    monkeypatch.setattr("server.media_export.datetime", FixtureClock)
    narrator = AudioPlan(kind="audio", revision_sha256="a" * 64, mode="full", model="flash38", voice="Kore",
                         transcript=("Read the evidence before writing. " * 550 + "\n\n") * 2)
    hero = HeroPlan(kind="hero", revision_sha256="a" * 64, prompt="A cover", alt="Cover",
                    model="gemini-nano-banana-3")
    audio_preview = preview_media(narrator)
    assert audio_preview["provider_calls"] == 2
    hero_approval = preview_media(hero)["approval_sha256"]
    ledger = tmp_path / "ledger.sqlite3"
    requested = []

    def provider(request):
        requested.append(request)
        return httpx.Response(429)

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        audio_approval = audio_preview["approval_sha256"]
        with pytest.raises(MediaCallLimitExceeded):
            run_media(client, "key", narrator, audio_approval, ledger, "narrator", daily_call_limit=1)
        assert not requested
        with pytest.raises(DeliveryError, match="quota"):
            run_media(client, "key", narrator, audio_approval, ledger, "narrator", daily_call_limit=2)
        assert len(requested) == 1
        with pytest.raises(MediaCallLimitExceeded) as denied:
            run_media(client, "key", hero, hero_approval, ledger, "editor", daily_call_limit=2)
        assert denied.value.reset_at == datetime(2026, 12, 13, tzinfo=timezone.utc)
        assert len(requested) == 1
        FixtureClock.day = 13
        with pytest.raises(DeliveryError, match="quota"):
            run_media(client, "key", hero, hero_approval, ledger, "editor", daily_call_limit=2)
    assert len(requested) == 2


def test_concurrent_media_reservations_share_the_same_cap(tmp_path):
    plan = HeroPlan(kind="hero", revision_sha256="b" * 64, prompt="A header", alt="A header",
                    model="gemini-nano-banana-2.1")
    approval = preview_media(plan)["approval_sha256"]
    ledger = tmp_path / "ledger.sqlite3"
    start = Barrier(2, timeout=10)

    def generate(owner):
        requested = []

        def provider(request):
            requested.append(request)
            return httpx.Response(429)

        with httpx.Client(transport=httpx.MockTransport(provider)) as client:
            start.wait()
            with pytest.raises(DeliveryError) as error:
                run_media(client, "key", plan, approval, ledger, owner, daily_call_limit=1)
        return bool(requested), isinstance(error.value, MediaCallLimitExceeded)

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(generate, ["first", "second"])) == [(False, True), (True, False)]


def test_approved_edit_checks_reference_identity_before_model_request(tmp_path):
    buffer = BytesIO()
    Image.new("RGB", (1300, 800), "#334455").save(buffer, "PNG")
    data = buffer.getvalue()
    digest = inspect_media_reference(data)["sha256"]
    plan = HeroPlan(kind="hero", revision_sha256="a" * 64, prompt="Use a blue background", alt="Blue background",
                    model="gemini-nano-banana-3", reference_sha256=digest)
    approval = preview_media(plan)
    assert approval["data_sent"] == "edit prompt and approved reference image"
    seen = []

    def gemini(request):
        inputs = json.loads(request.content)["input"]
        assert inputs[0]["mime_type"] == "image/png"
        assert base64.b64decode(inputs[0]["data"]) == data
        assert inputs[1] == {"type": "text", "text": plan.prompt}
        seen.append(1)
        return httpx.Response(200, json=response("image", data))

    with httpx.Client(transport=httpx.MockTransport(gemini)) as client:
        with pytest.raises(DeliveryError, match="exact reference image"):
            run_media(client, "key", plan, approval["approval_sha256"], tmp_path / "lease.db", "actor")
        assert not seen
        meta, _ = run_media(client, "key", plan, approval["approval_sha256"], tmp_path / "lease.db", "actor", data)
    assert seen == [1] and meta["reference_sha256"] == digest


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="optional real FFmpeg encoder is unavailable")
def test_optional_mp3_encoding_uses_a_real_local_encoder():
    buffer = BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        output.writeframes(b"\x00\x00" * 12_000)
    encoded = encode_mp3(buffer.getvalue())
    assert encoded.startswith((b"ID3", b"\xff\xf3")) and len(encoded) > 1000
