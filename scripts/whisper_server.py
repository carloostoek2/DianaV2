"""Self-hosted Whisper HTTP server (FastAPI + uvicorn, faster-whisper).

Run on a CUDA machine (e.g. a Colab T4):

    WHISPER_API_KEY=... python scripts/whisper_server.py

Endpoints:
    GET  /health      -> {"ok": true, "model_loaded": true, "busy": false, "model": "..."}
    POST /transcribe  -> multipart audio (+ optional language); returns JSON transcript
"""
from __future__ import annotations

import hmac
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from fastapi import FastAPI, File, Form, Request, UploadFile  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402

API_KEY = os.environ.get("WHISPER_API_KEY", "")
PORT = int(os.environ.get("WHISPER_PORT", "8000"))
MODEL_NAME = os.environ.get("WHISPER_MODEL", "medium")
MAX_AUDIO_SECONDS = float(os.environ.get("WHISPER_MAX_AUDIO_SECONDS", "300"))
_SAFE_SUFFIX_RE = re.compile(r"^\.[a-zA-Z0-9]{1,10}$")

app = FastAPI()
STATE = {"loaded": False, "error": None}
LOCK = threading.Lock()
EN_CURSO = {"n": 0}
ULTIMA = {"ts": None}
M: dict = {}


def _detect_device() -> str:
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda"
    except Exception:  # noqa: BLE001
        pass
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
    except Exception:  # noqa: BLE001
        pass
    return "cpu"


def _resolve_compute_type(device: str) -> str:
    configured = os.environ.get("WHISPER_COMPUTE_TYPE", "").strip()
    if configured:
        return configured
    return "float16" if device == "cuda" else "int8"


def _load() -> None:
    try:
        t0 = time.time()
        from faster_whisper import WhisperModel

        device = _detect_device()
        compute_type = _resolve_compute_type(device)
        model = WhisperModel(MODEL_NAME, device=device, compute_type=compute_type)
        # Warmup with 1s of silence so /health only reports ready once real
        # inference (cuBLAS/cuDNN/VAD) actually works on this runtime.
        warmup = np.zeros(16000, dtype=np.float32)
        warmup_segs, _ = model.transcribe(
            warmup,
            language="es",
            beam_size=1,
            vad_filter=True,
        )
        list(warmup_segs)
        M.update(model=model, device=device, compute_type=compute_type)
        STATE["loaded"] = True
        print(
            f"Whisper '{MODEL_NAME}' loaded in {time.time() - t0:.1f}s "
            f"on {device} ({compute_type})",
            flush=True,
        )
    except Exception as exc:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        STATE["error"] = f"{type(exc).__name__}: {exc}"


@app.on_event("startup")
def _startup() -> None:
    threading.Thread(target=_load, daemon=True).start()


def _actividad() -> None:
    ULTIMA["ts"] = time.time()


def _inactividad() -> dict:
    if EN_CURSO["n"] > 0:
        return {"last_request_ts": ULTIMA["ts"], "idle_seconds": 0.0, "busy": True}
    base = ULTIMA["ts"] if ULTIMA["ts"] is not None else time.time()
    return {
        "last_request_ts": ULTIMA["ts"],
        "idle_seconds": round(time.time() - base, 1),
        "busy": False,
    }


def _safe_suffix(filename: str | None) -> str:
    _, ext = os.path.splitext(filename or "")
    if ext and _SAFE_SUFFIX_RE.match(ext):
        return ext.lower()
    return ".audio"


def _decode_audio_ffmpeg(path: str) -> np.ndarray:
    """Decode any audio container to 16 kHz mono float32 PCM via ffmpeg.

    Bypasses PyAV (``av.open(..., metadata_errors="ignore")``), which breaks on
    newer PyAV releases (e.g. PyAV 19.x) shipped with ``faster-whisper``.
    """
    max_seconds = MAX_AUDIO_SECONDS + 1.0
    proc = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            path,
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-t",
            f"{max_seconds:.3f}",
            "-f",
            "f32le",
            "-",
        ],
        capture_output=True,
        check=False,
        timeout=60,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()[-300:]
        raise ValueError(f"no se pudo decodificar el audio: {err or 'ffmpeg falló'}")
    if not proc.stdout:
        raise ValueError("el audio no contiene muestras decodificables")
    return np.frombuffer(proc.stdout, dtype=np.float32)


def _error(msg: str, code: int = 400) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=code)


@app.get("/health")
def health() -> JSONResponse:
    payload = {
        "ok": STATE["loaded"],
        "model_loaded": STATE["loaded"],
        **_inactividad(),
        "model": MODEL_NAME,
    }
    if STATE["error"]:
        payload["error"] = STATE["error"]
    return JSONResponse(payload, status_code=200 if STATE["loaded"] else 503)


@app.post("/transcribe")
def transcribe(
    request: Request,
    audio: UploadFile = File(None),
    language: str = Form(""),
) -> Response:
    if not API_KEY or not hmac.compare_digest(
        request.headers.get("x-api-key", "").encode(), API_KEY.encode()
    ):
        return _error("clave inválida", 401)
    _actividad()
    if not STATE["loaded"]:
        return _error("el modelo todavía está cargando", 503)
    if audio is None:
        return _error("falta el archivo audio", 400)

    raw_lang = (language or "").strip()
    lang = None if not raw_lang or raw_lang.lower() == "auto" else raw_lang

    EN_CURSO["n"] += 1
    try:
        t0 = time.time()
        data = audio.file.read()
        if not data:
            return _error("archivo vacío", 400)

        suffix = _safe_suffix(audio.filename)
        model = M["model"]
        with tempfile.NamedTemporaryFile(suffix=suffix) as tmp:
            tmp.write(data)
            tmp.flush()
            audio_np = _decode_audio_ffmpeg(tmp.name)
        decoded_duration = float(len(audio_np)) / 16000.0
        if decoded_duration > MAX_AUDIO_SECONDS:
            return _error(
                f"audio dura más de {MAX_AUDIO_SECONDS:.0f} segundos",
                413,
            )
        with LOCK:
            segments, info = model.transcribe(
                audio_np,
                language=lang,
                beam_size=5,
                vad_filter=True,
            )
            duration = float(info.duration)
            if duration > MAX_AUDIO_SECONDS:
                return _error(
                    f"audio dura más de {MAX_AUDIO_SECONDS:.0f} segundos",
                    413,
                )
            text = " ".join(
                seg.text.strip()
                for seg in segments
                if getattr(seg, "text", None) and seg.text.strip()
            ).strip()

        _actividad()
        print(
            f"transcribe: {duration:.1f}s audio, lang={info.language}, "
            f"{time.time() - t0:.2f}s",
            flush=True,
        )
        return JSONResponse(
            {
                "text": text,
                "language": info.language,
                "duration": round(duration, 2),
            }
        )
    except ValueError as exc:
        return _error(str(exc), 400)
    except Exception as exc:  # noqa: BLE001
        return _error(f"{type(exc).__name__}: {exc}", 500)
    finally:
        EN_CURSO["n"] -= 1


if __name__ == "__main__":
    import uvicorn

    if not API_KEY:
        print(
            "WHISPER_API_KEY is empty; /transcribe will reject every request",
            file=sys.stderr,
        )
    uvicorn.run(app, host="127.0.0.1", port=PORT)
