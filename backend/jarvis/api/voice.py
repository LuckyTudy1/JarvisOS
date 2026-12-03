"""Voice endpoints: engine status, speech preview, transcription test and training data."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..runtime import JarvisRuntime
from ..security.auth import Principal
from ..security.speech_privacy import hide_example_speech, hide_voice_info, sees_speech
from ..voice.audio import MIC_RATE, read_wav
from ..voice.providers.base import ProviderUnavailable
from ..voice.training import TEST_PHRASES
from .deps import get_runtime, require

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])
MAX_UPLOAD = 2 * 1024 * 1024  # ~60 s of 16 kHz mono WAV


@router.get("/status")
def status(rt: JarvisRuntime = Depends(get_runtime), principal: Principal = Depends(require("system.read"))):
    full = sees_speech(principal)
    return rt.voice.status_summary() | {"pipelines": {d: p.info() if full else hide_voice_info(p.info())
                                                      for d, p in rt.devices.pipelines.items()}}


class SpeakBody(BaseModel):
    text: str = Field(min_length=1, max_length=600)


@router.post("/tts")
async def tts(body: SpeakBody, rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("voice.use"))):
    """Synthesise speech and return WAV (used by the dashboard to preview voices)."""
    clip = await rt.voice.synthesize(body.text)
    return Response(clip.to_wav(), media_type="audio/wav",
                    headers={"X-Speech-Engine": rt.voice.tts.name, "X-Is-Speech": str(rt.voice.tts.is_speech).lower()})


@router.post("/transcribe")
async def transcribe(request: Request, rt: JarvisRuntime = Depends(get_runtime),
                     _: Principal = Depends(require("voice.train"))):
    """Transcribe an uploaded WAV (body = audio/wav). The audio is not stored."""
    data = await request.body()
    if not data or len(data) > MAX_UPLOAD:
        raise HTTPException(413 if data else 400, "send a WAV file under 2 MB")
    try:
        clip = read_wav(data).resampled(MIC_RATE)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"not a readable WAV file: {exc}") from exc
    try:
        tr = await rt.voice.transcribe(clip.pcm)
    except ProviderUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"text": tr.text, "confidence": tr.confidence, "latency_ms": tr.latency_ms, "engine": tr.engine}


# ---------------------------------------------------------------------------- training
@router.get("/training")
def training(rt: JarvisRuntime = Depends(get_runtime), principal: Principal = Depends(require("system.read"))):
    examples = rt.training.examples(50)
    hidden = not sees_speech(principal)
    stats = rt.training.stats()
    if hidden:  # misheard words are pieces of what people said
        stats["misunderstood"] = []
    return {"stats": stats, "test_phrases": TEST_PHRASES,
            "examples": [hide_example_speech(e) for e in examples] if hidden else examples,
            "speech_hidden": hidden, "corrections": rt.training.corrections(),
            "vocabulary": rt.training.vocabulary()}


class CorrectBody(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@router.post("/training/examples/{example_id}/correct")
def correct_example(example_id: int, body: CorrectBody, rt: JarvisRuntime = Depends(get_runtime),
                    principal: Principal = Depends(require("voice.train"))):
    if not sees_speech(principal):  # correcting needs seeing what was heard, which is owner/admin only
        raise HTTPException(403, "only owners and admins can see and correct what was said")
    try:
        rt.training.correct_example(example_id, body.text)
    except KeyError as exc:
        raise HTTPException(404, "no such example") from exc
    rt.audit.record(principal.username, "voice.training.correct", str(example_id), "ok")
    return {"ok": True, "stats": rt.training.stats()}


class ExampleBody(BaseModel):
    recognised: str = Field(min_length=1, max_length=500)
    confirmed: str = Field(min_length=1, max_length=500)
    is_test: bool = False


@router.post("/training/examples")
def add_example(body: ExampleBody, rt: JarvisRuntime = Depends(get_runtime),
                _: Principal = Depends(require("voice.train"))):
    outcome = "confirmed" if body.recognised.strip().lower() == body.confirmed.strip().lower() else "manual"
    ex = rt.training.record(body.recognised, body.confirmed, outcome, source="dashboard", is_test=body.is_test)
    return {"id": ex, "outcome": outcome}


class CorrectionBody(BaseModel):
    heard: str = Field(min_length=1, max_length=120)
    replacement: str = Field(min_length=1, max_length=120)


@router.post("/corrections")
def add_correction(body: CorrectionBody, rt: JarvisRuntime = Depends(get_runtime),
                   principal: Principal = Depends(require("voice.train"))):
    try:
        cid = rt.training.add_correction(body.heard, body.replacement)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    rt.audit.record(principal.username, "voice.correction.add", body.heard, "ok")
    return {"id": cid}


@router.delete("/corrections/{cid}")
def delete_correction(cid: int, rt: JarvisRuntime = Depends(get_runtime),
                      principal: Principal = Depends(require("voice.train"))):
    rt.training.delete_correction(cid)
    return {"ok": True}


class VocabBody(BaseModel):
    phrase: str = Field(min_length=1, max_length=80)
    kind: str = Field("term", pattern="^(term|name|place|device|other)$")


@router.post("/vocabulary")
def add_vocab(body: VocabBody, rt: JarvisRuntime = Depends(get_runtime),
              _: Principal = Depends(require("voice.train"))):
    try:
        return {"id": rt.training.add_vocabulary(body.phrase, body.kind)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/vocabulary/{vid}")
def delete_vocab(vid: int, rt: JarvisRuntime = Depends(get_runtime), _: Principal = Depends(require("voice.train"))):
    rt.training.delete_vocabulary(vid)
    return {"ok": True}
