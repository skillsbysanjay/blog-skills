"""Create and execute exact, approved hero-image and narration plans."""

from __future__ import annotations

import base64
import binascii
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hmac
from importlib import import_module
from io import BytesIO
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path
from typing import Annotated, Any, Literal
import wave
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import httpx
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, model_validator

from server.delivery_core import DeliveryError, MAX_HERO, hero_bytes, json_bytes, sha256
from server.google_reports import google_json


tts = import_module("skills.blog-audio.scripts.generate_audio")
INTERACTIONS_API = "https://generativelanguage.googleapis.com/v1beta/interactions"
PRICING_URL = "https://aistudio.google.com/docs/pricing"
MAX_AUDIO_BYTES = 80 * 1024 * 1024
MAX_MEDIA_RESPONSE = 24 * 1024 * 1024
DEFAULT_MEDIA_DAILY_CALL_LIMIT = 24
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class HeroPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["hero"]
    revision_sha256: Revision
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4_000)]
    alt: Label
    model: Literal["gemini-3.1-flash-lite-image", "gemini-nano-banana-2.1", "gemini-nano-banana-3"]
    rights: Label | None = None
    attempt_label: Label | None = None
    reference_sha256: Revision | None = None


class AudioPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["audio"]
    revision_sha256: Revision
    mode: Literal["full", "summary", "dialogue"]
    transcript: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200_000)]
    model: Literal["flash38", "flash-lite38"]
    voice: Label
    second_voice: Label | None = None
    attempt_label: Label | None = None
    audio_format: Literal["wav", "mp3"] = "wav"

    @model_validator(mode="after")
    def voice_matches_mode(self):
        if self.voice not in tts.VOICES or (self.second_voice is not None and self.second_voice not in tts.VOICES):
            raise ValueError("Choose a Gemini prebuilt voice.")
        if (self.mode == "dialogue") != (self.second_voice is not None):
            raise ValueError("Use two voices for dialogue and one for a summary or read-aloud.")
        return self


MediaPlan = Annotated[HeroPlan | AudioPlan, Field(discriminator="kind")]
PLAN_ADAPTER = TypeAdapter(MediaPlan)


class MediaCallLimitExceeded(DeliveryError):
    def __init__(self, reset_at: datetime):
        super().__init__("This approved plan exceeds the remaining daily Gemini media call allowance.")
        self.reset_at = reset_at


def _chunks(plan: AudioPlan) -> list[str]:
    try:
        chunks = tts.plan_chunks(plan.transcript, plan.second_voice, plan.model)
    except ValueError as exc:
        raise DeliveryError(str(exc)) from exc
    if not 1 <= len(chunks) <= tts.DEFAULT_MAX_CHUNKS or any(
        tts.estimate_input_tokens(chunk) > tts.MAX_INPUT_TOKENS for chunk in chunks
    ):
        raise DeliveryError("The transcript exceeds the approved narration limits. Split it into separately approved sections.")
    return chunks


def preview_media(plan: MediaPlan) -> dict:
    content = plan.model_dump(mode="json")
    details: dict[str, Any] = {
        "provider": "Gemini", "pricing_url": PRICING_URL,
        "provider_calls": 1, "data_sent": "illustration prompt", "output": "1200 × 630 JPEG",
    }
    approval_material = {"plan": content, "contract_version": 1}
    if isinstance(plan, AudioPlan):
        chunks = _chunks(plan)
        details.update(provider_calls=len(chunks), data_sent="approved speech transcript",
                       output=f"{plan.audio_format.upper()} and text transcript", provider_model=tts.MODELS[plan.model],
                       cost_estimate=tts.estimate_cost(plan.transcript, plan.model)["cost_estimate"])
        approval_material["chunks"] = chunks
        approval_material["provider_model"] = details["provider_model"]
        approval_material["estimated_cost"] = details["cost_estimate"]
    elif plan.reference_sha256:
        details["data_sent"] = "edit prompt and approved reference image"
    return {"status": "approval_required", "plan": content, **details,
            "approval_sha256": sha256(json_bytes(approval_material))}


def approve_media(plan: MediaPlan, approval: str) -> dict:
    details = preview_media(plan)
    if not approval.isascii() or not hmac.compare_digest(approval, details["approval_sha256"]):
        raise DeliveryError("The approval does not match this media plan. Prepare and review the current plan again.")
    return details


def _media_bytes(client: httpx.Client, key: str, kind: str, payload: dict) -> bytes:
    result = google_json(
        client, "POST", INTERACTIONS_API, headers={"x-goog-api-key": key}, body=payload,
        size_limit=MAX_MEDIA_RESPONSE, timeout=90,
    )
    try:
        if result.get("status") in {"failed", "cancelled", "incomplete"}:
            raise ValueError("Incomplete interaction.")
        for step in reversed(result.get("steps", [])):
            if step.get("type") != "model_output":
                continue
            for item in reversed(step.get("content", [])):
                if item.get("type") == kind:
                    data = base64.b64decode(item["data"], validate=True)
                    if data:
                        return data
    except (AttributeError, KeyError, TypeError, ValueError, binascii.Error) as exc:
        raise DeliveryError(f"Gemini returned malformed {kind} data.") from exc
    raise DeliveryError(f"Gemini returned no usable {kind} output.")


def inspect_media_reference(data: bytes) -> dict:
    if not data or len(data) > MAX_HERO:
        raise DeliveryError("Use a reference image of at most 5 MiB.")
    try:
        with Image.open(BytesIO(data)) as image:
            mime_type = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}.get(image.format)
            if not mime_type or image.width * image.height > 16_000_000 or getattr(image, "is_animated", False):
                raise ValueError("Unsupported reference image.")
            image.verify()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise DeliveryError("Use a static PNG, JPEG or WebP reference image of at most 16 megapixels.") from exc
    return {"sha256": sha256(data), "mime_type": mime_type, "bytes": len(data)}


def validate_media_inputs(plan: MediaPlan, reference: bytes | None) -> None:
    expected = plan.reference_sha256 if isinstance(plan, HeroPlan) else None
    if expected is not None:
        if reference is None or inspect_media_reference(reference)["sha256"] != expected:
            raise DeliveryError("Attach the exact reference image approved in this plan.")
    elif reference is not None:
        raise DeliveryError("Prepare a media plan that includes the attached reference image.")
    if isinstance(plan, AudioPlan) and plan.audio_format == "mp3" and not shutil.which("ffmpeg"):
        raise DeliveryError("The server has no MP3 encoder. Prepare a WAV plan or install FFmpeg before approval.")


def _hero(client: httpx.Client, key: str, plan: HeroPlan, reference: bytes | None) -> tuple[str, bytes]:
    prompt = plan.prompt
    if reference is not None:
        image = inspect_media_reference(reference)
        prompt = [{"type": "image", "mime_type": image["mime_type"], "data": base64.b64encode(reference).decode("ascii")},
                  {"type": "text", "text": plan.prompt}]
    raw = _media_bytes(client, key, "image", {
        "model": plan.model, "input": prompt,
        "response_format": {"type": "image", "mime_type": "image/jpeg", "aspect_ratio": "16:9",
                            "image_size": "2K" if plan.model != "gemini-3.1-flash-lite-image" else "1K"},
    })
    try:
        with Image.open(BytesIO(raw)) as image:
            if image.format not in {"PNG", "JPEG", "WEBP"} or image.width * image.height > 16_000_000:
                raise ValueError("Image format or size is outside the permitted range.")
            fitted = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (1200, 630), Image.Resampling.LANCZOS)
            output = BytesIO()
            fitted.save(output, "JPEG", quality=91, optimize=True)
        return hero_bytes(base64.b64encode(output.getvalue()).decode("ascii"))
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise DeliveryError("Gemini did not produce a usable hero image.") from exc


def _narration(client: httpx.Client, key: str, plan: AudioPlan) -> tuple[bytes, float]:
    buffer = BytesIO()
    total = 0
    with wave.open(buffer, "wb") as output:
        output.setparams((tts.CHANNELS, tts.SAMPLE_WIDTH, tts.SAMPLE_RATE, 0, "NONE", "not compressed"))
        for chunk in _chunks(plan):
            if plan.second_voice:
                inputs = tts._create_38_multi_speaker_input(chunk)
                voices = {"speakers": [{"speaker": "Speaker1", "voice": plan.voice},
                                       {"speaker": "Speaker2", "voice": plan.second_voice}]}
            else:
                inputs = tts._create_38_single_speaker_input(chunk)
                voices = [{"voice": plan.voice}]
            raw = _media_bytes(client, key, "audio", {
                "model": tts.MODELS[plan.model], "input": inputs, "response_format": {"type": "audio"},
                "generation_config": {"speech_config": voices},
            })
            try:
                with wave.open(BytesIO(raw), "rb") as source:
                    if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (
                        tts.CHANNELS, tts.SAMPLE_WIDTH, tts.SAMPLE_RATE,
                    ) or not source.getnframes() or source.getcomptype() != "NONE":
                        raise ValueError("Unexpected audio encoding.")
                    frame_count = source.getnframes()
                    byte_count = frame_count * tts.CHANNELS * tts.SAMPLE_WIDTH
                    if total + byte_count > MAX_AUDIO_BYTES:
                        raise DeliveryError("The narration exceeds the local asset size limit.")
                    pcm = source.readframes(frame_count)
                    if len(pcm) != byte_count:
                        raise ValueError("Truncated audio.")
            except DeliveryError:
                raise
            except (wave.Error, EOFError, ValueError) as exc:
                raise DeliveryError("Gemini returned incompatible WAV audio.") from exc
            output.writeframesraw(pcm)
            total += len(pcm)
    return buffer.getvalue(), total / (tts.SAMPLE_RATE * tts.CHANNELS * tts.SAMPLE_WIDTH)


def encode_mp3(wav: bytes) -> bytes:
    encoder = shutil.which("ffmpeg")
    if encoder is None:
        raise DeliveryError("The server has no MP3 encoder.")
    try:
        result = subprocess.run(
            [encoder, "-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "pipe",
             "-f", "wav", "-i", "pipe:0", "-map", "0:a:0", "-codec:a", "libmp3lame",
             "-b:a", "96k", "-f", "mp3", "pipe:1"],
            input=wav, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DeliveryError("MP3 encoding could not finish.") from exc
    if result.returncode or not result.stdout:
        raise DeliveryError("MP3 encoding could not finish.")
    return result.stdout


def _reserve_media_calls(ledger: Path, owner: str, approval: str, calls: int, daily_call_limit: int) -> None:
    attempt = sha256(json_bytes([owner, approval]))
    with closing(sqlite3.connect(ledger)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("CREATE TABLE IF NOT EXISTS media_attempts (approval TEXT PRIMARY KEY)")
        connection.execute("CREATE TABLE IF NOT EXISTS media_daily_calls (day TEXT PRIMARY KEY, calls INTEGER NOT NULL)")
        if connection.execute("INSERT OR IGNORE INTO media_attempts VALUES (?)", (attempt,)).rowcount != 1:
            raise DeliveryError("This approved media plan was already attempted.")
        midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        day = midnight.date().isoformat()
        row = connection.execute("SELECT calls FROM media_daily_calls WHERE day = ?", (day,)).fetchone()
        used = row[0] if row is not None else 0
        if used + calls > daily_call_limit:
            raise MediaCallLimitExceeded(midnight + timedelta(days=1))
        connection.execute("INSERT INTO media_daily_calls VALUES (?, ?) "
                           "ON CONFLICT(day) DO UPDATE SET calls = excluded.calls", (day, used + calls))


def run_media(client: httpx.Client, key: str, plan: MediaPlan, approval: str,
              ledger: Path, owner: str, reference: bytes | None = None, *,
              daily_call_limit: int = DEFAULT_MEDIA_DAILY_CALL_LIMIT) -> tuple[dict, bytes]:
    details = approve_media(plan, approval)
    validate_media_inputs(plan, reference)
    _reserve_media_calls(ledger, owner, approval, details["provider_calls"], daily_call_limit)
    if isinstance(plan, HeroPlan):
        filename, asset = _hero(client, key, plan, reference)
        metadata = {"kind": "hero", "alt": plan.alt, "credit": f"AI-generated with {plan.model}",
                    "rights": plan.rights, "filename": filename, "model": plan.model,
                    "reference_sha256": plan.reference_sha256}
        files = {filename: asset}
    else:
        asset, duration = _narration(client, key, plan)
        filename = f"narration.{plan.audio_format}"
        if plan.audio_format == "mp3":
            asset = encode_mp3(asset)
        metadata = {"kind": "audio", "mode": plan.mode, "filename": filename,
                    "transcript_filename": "transcript.txt", "duration_seconds": round(duration, 3),
                    "model": tts.MODELS[plan.model], "approved_provider_calls": details["provider_calls"]}
        files = {filename: asset, "transcript.txt": plan.transcript.encode("utf-8") + b"\n"}
    metadata.update(revision_sha256=plan.revision_sha256, approval_sha256=approval, asset_sha256=sha256(asset))
    archive = BytesIO()
    with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
        for name, content in files.items():
            bundle.writestr(name, content)
        bundle.writestr("media.json", json_bytes(metadata))
    return metadata, archive.getvalue()


def load_media_hero(archive: bytes, revision_sha256: str) -> tuple[str, str]:
    try:
        with ZipFile(BytesIO(archive)) as bundle:
            metadata = json.loads(bundle.read("media.json"))
            if metadata["kind"] != "hero" or metadata["filename"] != "hero.jpg":
                raise DeliveryError("The selected media job does not contain a generated hero.")
            if metadata["revision_sha256"] != revision_sha256:
                raise DeliveryError("The generated hero was approved for a different Markdown revision.")
            if bundle.getinfo("hero.jpg").file_size > MAX_HERO:
                raise DeliveryError("The generated hero exceeds the delivery image limit.")
            data = bundle.read("hero.jpg")
            if metadata["asset_sha256"] != sha256(data):
                raise DeliveryError("The generated hero failed its integrity check.")
            credit = metadata["credit"]
    except DeliveryError:
        raise
    except (BadZipFile, KeyError, TypeError, ValueError) as exc:
        raise DeliveryError("The generated hero archive is unreadable.") from exc
    return base64.b64encode(data).decode("ascii"), credit
