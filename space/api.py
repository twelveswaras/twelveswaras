"""Headless inference API for the twelveswaras recognizer (the decoupled backend).

The recognizer used to be a Gradio app that rendered its own UI. In the decoupled architecture
the UI lives first-party on the site (Cloudflare Pages) and this is a pure JSON API. No UI, no
branding: the front end renders everything.

    POST /identify   multipart: audio=<file>   ->
      {
        "no_prediction": false,
        "tonic_hz": 147.0,
        "heard_seconds": 42.3,
        "top3": [{"raaga": "Kalyāṇi", "tradition": "carnatic", "confidence": 0.91}, ...],
        "swara_activation": [12 floats]   # tonic-normalized pitch-class mass, folded to the 12
                                          # swara positions (Sa first) — drives the wheel glow
      }
    GET /health  ->  {"status": "ok", "raagas": 70, "traditions": {"carnatic": 40, "hindustani": 30},
                      "sa_picker": "sa_pick-2026-12-28"}     (null: Sa is Essentia's alone)
    GET /warm    ->  {"warm": bool}   starts the cold-start priming once, answers at once

Runs the EXACT production pipeline (essentia predominant pitch + essentia tonic -> windowed TDMS
and swara phrases -> XGBoost fused with the swara chains). A plain FastAPI app, served from a
Cloudflare Container (cloudflare/recognizer). Requires the numpy<2 inference stack
(requirements-api.txt).
"""
from __future__ import annotations

import os
import tempfile
import threading

import numpy as np
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from raaga_id import pitch_extract
from raaga_id.config import MODELS_DIR, TOP_K
from raaga_id.model import RaagaXGB
from raaga_id.tradition import tradition_counts, tradition_of

MODEL_PATH = os.environ.get("MODEL_PATH", str(MODELS_DIR / "raaga_xgb.json"))
SWARAS = 12

app = FastAPI(title="twelveswaras recognizer API", docs_url="/docs", redoc_url=None)
# CORS is permissive here because the public entry point is the Cloudflare Worker (same-origin to
# the browser); direct browser calls are allowed too for local dev.
app.add_middleware(
    CORSMiddleware, allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["*"],
)

_model = None
_model_lock = threading.Lock()   # the /warm thread and a visitor's first identify can race


def model() -> RaagaXGB:
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                m = RaagaXGB.load(MODEL_PATH)
                pitch_extract.warmup()   # pay the essentia import cost once, at first call
                _model = m
    return _model


# ---- cold-start priming -----------------------------------------------------------------------
# A sleeping recognizer took 42.6 s to give its first answer (2026-10-24), and most visitors gave
# up inside that window. The page pings /warm on load; this pays every first-call cost in the
# background (model load, essentia import, and one real pass of the pipeline) so a visitor's first
# identify does not.
_warm_lock = threading.Lock()
_warm = {"started": False, "done": False}


def decode(raw: bytes, suffix: str):
    """Upload bytes -> (mono audio, its native sample rate), decoding only as much as is ever
    analysed (ANALYSED_SECONDS) rather than a whole concert. Shared by /identify and _prime, so
    priming pays exactly the first-call costs a real upload would.

    Writes a temp file so librosa can fall back to ffmpeg (audioread) for compressed formats
    (webm/opus from the browser, m4a/mp3 from uploads); soundfile-on-BytesIO can't read those.
    """
    import librosa

    tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    try:
        tmp.write(raw)
        tmp.close()
        return librosa.load(tmp.name, sr=None, mono=True, duration=pitch_extract.ANALYSED_SECONDS)
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


def _prime() -> None:
    """Pay every first-call cost the way a real request would. The biggest is the first
    librosa.load in a process (numba compiling librosa, ~30 s on the container), which only
    decoding a real file triggers, so the priming clip goes through decode() as a WAV upload.
    Also run at image build time (see the Dockerfile) to bake the compiled code into the image."""
    import io

    import soundfile as sf

    try:
        m = model()
        buf = io.BytesIO()
        sf.write(buf, pitch_extract.priming_clip(), pitch_extract.TONIC_SR, format="WAV")
        y, sr = decode(buf.getvalue(), ".wav")
        windows, _tonic, _secs, _pcd, phrases = pitch_extract.audio_to_features(y, sr)
        if windows:
            m.aggregate_top_k(np.vstack(windows), k=TOP_K, phrases=phrases)
    finally:
        _warm["done"] = True


@app.get("/warm")
def warm():
    with _warm_lock:
        if not _warm["started"]:
            _warm["started"] = True
            threading.Thread(target=_prime, daemon=True).start()
    return {"warm": _warm["done"]}


def fold_swaras(pcd) -> list[float]:
    """Fold the tonic-normalized pitch-class distribution (PCD_BINS bins over the octave) into the
    12 swara positions, Sa first. This is the real data the wheel lights up with."""
    if pcd is None:
        return [0.0] * SWARAS
    a = np.asarray(pcd, dtype=float)
    if a.size < SWARAS or a.sum() <= 0:
        return [0.0] * SWARAS
    per = a.size // SWARAS
    out = [float(a[i * per:(i + 1) * per].sum()) for i in range(SWARAS)]
    s = sum(out) or 1.0
    return [round(v / s, 4) for v in out]


@app.get("/health")
def health():
    classes = model().classes
    return {"status": "ok", "raagas": len(classes), "traditions": tradition_counts(classes),
            "sa_picker": pitch_extract.sa_picker_version()}


@app.post("/identify")
async def identify(audio: UploadFile = File(...), contribute: str = Form("no")):
    m = model()
    raw = await audio.read()
    suffix = os.path.splitext(audio.filename or "")[1] or ".webm"
    try:
        y, sr = decode(raw, suffix)
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": "could not decode audio", "detail": str(e)[:200]}, status_code=400)

    windows, tonic, heard, pcd, phrases = pitch_extract.audio_to_features(y, sr)
    if not windows:
        # Say WHY there is no prediction. Nearly half of live sessions end here, and until now the
        # response carried no reason, so the single biggest failure mode was invisible in telemetry.
        # The triple is enough to tell the three cases apart (see audio_to_features).
        if not heard:
            reason = "too_short"            # below MIN_CLIP_SECONDS; the estimator never ran
        elif tonic is None:
            reason = "tonic_failed"         # no drone / unclear audio: Sa could not be estimated
        else:
            reason = "no_windows"           # Sa found, but every window failed the voiced-fraction gate
        return {
            "no_prediction": True,
            "reason": reason,
            "tonic_hz": round(float(tonic), 1) if tonic else None,
            "heard_seconds": round(float(heard or 0), 1),
            "top3": [],
            "swara_activation": fold_swaras(pcd),
        }

    preds = m.aggregate_top_k(np.vstack(windows), k=TOP_K, phrases=phrases)
    return {
        "no_prediction": False,
        "tonic_hz": round(float(tonic), 1),
        "heard_seconds": round(float(heard), 1),
        # `raaga` is the display name; the tradition tag is split off into its own field.
        "top3": [_pred_json(p) for p in preds],
        "swara_activation": fold_swaras(pcd),
    }


def _pred_json(p):
    name, trad = tradition_of(p.raaga)
    return {"raaga": name, "tradition": trad, "confidence": round(float(p.confidence), 4)}
