#!/usr/bin/env python3
"""Local API adapter for the audio.cpp MiniMax-Music3 BF16 runtime."""

from __future__ import annotations

import asyncio
import io
import json
import math
import os
import signal
import subprocess
import threading
import time
import wave
from pathlib import Path
import urllib.error
import urllib.request

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field


MODEL_ID = "minimax-music3-bf16"
MODEL_PATH = Path(os.environ.get(
    "MINIMAX_MUSIC3_MODEL_PATH",
    "/home/sjcta/software/minimax-music3-audiocpp/models/MiniMax-Music3-GGUF",
))
MODEL_REVISION = os.environ.get(
    "MINIMAX_MUSIC3_MODEL_REVISION",
    "2a19a42dd84d9ab9411316977ff3c9fd143ab214",
)
RUNTIME_REVISION = os.environ.get(
    "MINIMAX_MUSIC3_RUNTIME_REVISION",
    "26dcb5c4cf5aa016ae6285096a7b45f2671e5d17",
)
PORT = int(os.environ.get("MINIMAX_MUSIC3_PORT", "18215"))
RUNTIME_PORT = int(os.environ.get("MINIMAX_MUSIC3_RUNTIME_PORT", "18216"))
RUNTIME_BINARY = Path(os.environ.get(
    "MINIMAX_MUSIC3_RUNTIME_BINARY",
    "/home/sjcta/software/minimax-music3-audiocpp/audio.cpp/build/linux-cuda-release/bin/audiocpp_server",
))
RUNTIME_CONFIG = Path(os.environ.get(
    "MINIMAX_MUSIC3_RUNTIME_CONFIG",
    "/home/sjcta/software/minimax-music3-audiocpp/server-bf16.json",
))
REQUIRED_MODEL_FILES = {
    "config.json": 107,
    "config/language_model.json": 1596,
    "config/rvq_depth_decoder.json": 274,
    "config/condition_encoder.json": 292,
    "config/transformer.json": 294,
    "config/vocoder.json": 251,
    "tokenizer/tokenizer.json": 11423801,
    "tokenizer/tokenizer_config.json": 377,
    "language_model_bf16.gguf": 17169011872,
    "rvq_depth_decoder_bf16.gguf": 1292061152,
    "condition_encoder.gguf": 100677184,
    "transformer_bf16.gguf": 9727686016,
    "vocoder.gguf": 216704192,
}
OUTPUT_FORMATS = {
    "wav": ("audio/wav", []),
    "mp3": ("audio/mpeg", ["-codec:a", "libmp3lame", "-b:a", "320k", "-f", "mp3"]),
    "ogg": ("audio/ogg", ["-codec:a", "libvorbis", "-q:a", "6", "-f", "ogg"]),
}
INSTRUMENTAL_TAG_SECONDS = 1.75
_runtime_process: subprocess.Popen | None = None
_runtime_lock = threading.Lock()
_generation_lock = asyncio.Lock()
_loaded_at = 0.0


class SpeechRequest(BaseModel):
    model: str = MODEL_ID
    input: str = Field(min_length=1, max_length=20000)
    instructions: str = Field(min_length=1, max_length=20000)
    response_format: str = "wav"
    seed: int = 0
    audio_duration: float = Field(default=30.0, ge=10.0, le=300.0)
    vocal_mode: str = "vocal"
    rights_confirmed: bool = False
    stream: bool = False


app = FastAPI(title="MiniMax-Music3 Local Worker", version="1.0")


def _model_complete() -> bool:
    return all(
        (MODEL_PATH / relative).is_file()
        and (MODEL_PATH / relative).stat().st_size == expected_size
        for relative, expected_size in REQUIRED_MODEL_FILES.items()
    )


def _runtime_health(timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{RUNTIME_PORT}/health", timeout=timeout) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def _start_runtime() -> None:
    global _runtime_process, _loaded_at
    if _runtime_health():
        return
    with _runtime_lock:
        if _runtime_health():
            return
        if not _model_complete():
            raise RuntimeError(f"BF16 model is incomplete: {MODEL_PATH}")
        if not RUNTIME_BINARY.is_file() or not RUNTIME_CONFIG.is_file():
            raise RuntimeError("audio.cpp runtime binary or config is missing")
        _runtime_process = subprocess.Popen(
            [str(RUNTIME_BINARY), "--config", str(RUNTIME_CONFIG)],
            cwd=str(RUNTIME_BINARY.parents[3]),
        )
        deadline = time.time() + 60
        while time.time() < deadline:
            if _runtime_process.poll() is not None:
                raise RuntimeError(f"audio.cpp exited with code {_runtime_process.returncode}")
            if _runtime_health():
                _loaded_at = time.time()
                return
            time.sleep(0.5)
        raise RuntimeError("audio.cpp did not become healthy within 60 seconds")


def _stop_runtime() -> None:
    global _runtime_process
    process = _runtime_process
    if process is None or process.poll() is not None:
        return
    process.send_signal(signal.SIGTERM)
    try:
        process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)
    _runtime_process = None


def _instrumental_lyrics(duration_seconds: float) -> str:
    count = max(6, int(math.ceil(float(duration_seconds) / INSTRUMENTAL_TAG_SECONDS)))
    return "\n".join("[instrumental]" for _ in range(count))


def _fit_wav_duration(content: bytes, duration_seconds: float) -> bytes:
    """Trim or zero-pad PCM WAV output to the selected duration exactly."""
    target_seconds = max(0.1, float(duration_seconds))
    try:
        source = wave.open(io.BytesIO(content), "rb")
    except (EOFError, wave.Error) as exc:
        raise RuntimeError("audio.cpp did not return a readable PCM WAV") from exc
    with source:
        params = source.getparams()
        frames = source.readframes(source.getnframes())
    frame_width = int(params.nchannels) * int(params.sampwidth)
    if frame_width <= 0 or int(params.framerate) <= 0:
        raise RuntimeError("audio.cpp returned WAV with invalid audio parameters")
    target_frames = max(1, int(round(target_seconds * int(params.framerate))))
    target_bytes = target_frames * frame_width
    frames = frames[:target_bytes]
    if len(frames) < target_bytes:
        frames += b"\x00" * (target_bytes - len(frames))
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setparams(params._replace(nframes=target_frames))
        writer.writeframes(frames)
    return output.getvalue()


@app.on_event("startup")
def startup() -> None:
    _start_runtime()


@app.on_event("shutdown")
def shutdown() -> None:
    _stop_runtime()


def _generate(req: SpeechRequest) -> bytes:
    _start_runtime()
    instrumental = str(req.vocal_mode or "").strip().lower() == "instrumental"
    lyrics = _instrumental_lyrics(req.audio_duration) if instrumental else req.input.strip()
    caption = req.instructions.strip()
    if instrumental:
        caption = (
            "Instrumental only. No vocals, no singing, no spoken words, no choir, "
            "no vocal chops.\n" + caption
        )
    body = {
        "model": MODEL_ID,
        "input": caption,
        "seed": int(req.seed) % (2**32),
        "response_format": "wav",
        "options": {
            "lyrics": lyrics,
            "duration_sec": float(req.audio_duration),
            "num_inference_steps": 30,
        },
    }
    request = urllib.request.Request(
        f"http://127.0.0.1:{RUNTIME_PORT}/v1/audio/speech",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=4 * 60 * 60) as response:
            wav = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"audio.cpp HTTP {exc.code}: {detail[:1200]}") from exc
    if len(wav) < 44 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        raise RuntimeError("audio.cpp did not return a valid WAV")
    wav = _fit_wav_duration(wav, req.audio_duration)
    output_format = req.response_format.lower()
    if output_format == "wav":
        return wav
    _mime, codec_args = OUTPUT_FORMATS[output_format]
    converted = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0", *codec_args, "pipe:1"],
        input=wav,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if converted.returncode != 0 or not converted.stdout:
        raise RuntimeError(f"ffmpeg {output_format} conversion failed: {converted.stderr.decode('utf-8', 'replace')[:800]}")
    return converted.stdout


@app.get("/health")
def health():
    runtime_healthy = _runtime_health()
    model_complete = _model_complete()
    return {
        "ok": model_complete and runtime_healthy,
        "engines": ["minimax_music3"],
        "model": MODEL_ID,
        "precision": "bf16",
        "revision": MODEL_REVISION,
        "runtime_revision": RUNTIME_REVISION,
        "model_complete": model_complete,
        "runtime_healthy": runtime_healthy,
        "loaded": runtime_healthy,
        "loaded_at": _loaded_at,
    }


@app.post("/v1/audio/speech")
async def speech(req: SpeechRequest):
    if req.model not in {MODEL_ID, "minimax_music3", "MiniMaxAI/MiniMax-Music3"}:
        raise HTTPException(400, "unsupported model")
    if req.response_format.lower() not in OUTPUT_FORMATS or req.stream:
        raise HTTPException(400, "only non-streaming WAV, MP3, and OGG output is supported")
    if not req.rights_confirmed:
        raise HTTPException(400, "rights confirmation is required")
    async with _generation_lock:
        try:
            audio = await asyncio.to_thread(_generate, req)
        except Exception as exc:
            raise HTTPException(500, str(exc)[:1200]) from exc
    media_type = OUTPUT_FORMATS[req.response_format.lower()][0]
    return Response(
        audio,
        media_type=media_type,
        headers={
            "X-MiniMax-Model": MODEL_ID,
            "X-MiniMax-Precision": "bf16",
            "X-Audio-Format": req.response_format.lower(),
        },
    )


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT, workers=1)
