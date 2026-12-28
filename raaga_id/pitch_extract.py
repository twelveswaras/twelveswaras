"""Inference-time audio -> model feature windows.

Extracts the predominant-melody pitch (essentia PredominantPitchMelodia) and the tonic
(essentia TonicIndianArtMusic, which exploits the drone), then builds windowed TDMS (D28) and
each window's swara phrases via features.model_windows, the SAME features the model trains on. This is the audio->feature
path for a RAW upload; the annotated-corpus path (data.iter_pitch_clips) uses each dataset's
own pitch+tonic instead.

Tonic was compiam TonicIndianMultiPitch until 2026-09-14. Swapped after the first
ground-truth benchmark (tools/tonic_bench, vs Saraga ctonic, identical audio, 150s, n=39):
TonicIndianArtMusic scores 90% vs 87% clean and 59% vs 46% on degraded audio. On all 197
annotated Saraga Carnatic recordings (2026-11) it scores 80%, and 33 of its 38 misses are Pa or Ma
taken for Sa. compiam is no longer imported here, but stays in the env because it pins numpy<2.

REQUIRES the numpy<2 inference env (environment-inference.yml): essentia's compute is
broken under numpy 2.x. essentia is imported lazily so this module still imports
(harmlessly) in the numpy-2.x training env.
"""
from __future__ import annotations

import logging
import os

import numpy as np

from . import features, sa_pick
from .config import INFER_MAX_WINDOWS, INFER_SECONDS, MIN_CLIP_SECONDS, PCD_BINS, TDMS_HOP_S, TONIC_SECONDS

TONIC_SR = 44100          # essentia's native rate for pitch + tonic
# The most of any upload that is ever analysed (the tonic hears TONIC_SECONDS, the melody
# INFER_SECONDS), so callers decode only this much instead of a whole concert.
ANALYSED_SECONDS = max(TONIC_SECONDS, INFER_SECONDS)
MELODIA_HOP = 128

_MELODIA = None
_TONIC = None
_PICKER: list = []          # [the learned Sa picker or None], loaded once
log = logging.getLogger(__name__)


# Sa search range. 100 Hz is deliberately NOT raised: a higher floor scores better on the degraded
# benchmark, but only because Saraga's annotated tonics span just 131-197 Hz. Real tonics go lower
# (the Shaale corpus reaches 103.9 Hz), and a floor above those makes a low-voiced singer's Sa
# unfindable by construction. Better to keep the honest range than to buy points on a narrow sample.
TONIC_MIN_HZ = 100.0
TONIC_MAX_HZ = 375.0


class _TonicEstimator:
    """Sa from the drone, via essentia TonicIndianArtMusic.

    Benchmarked against Saraga's ground-truth ctonic (tools/tonic_bench), identical audio, 150s,
    n=39 (80% on all n=197, 2026-11): this beat the previous compiam TonicIndianMultiPitch wrapper 90% vs 87% on clean and
    **59% vs 46% on degraded audio**, which is where we actually lose (a wrong Sa mis-normalises the
    TDMS and yields a confident WRONG raaga, the worst failure a learning tool can have).

    A FRESH algorithm is built per call on purpose. Essentia algorithm objects are stateful: reusing
    one raises "No peak locations" on its second compute. compiam hid this by re-instantiating
    internally, so caching its wrapper was safe; caching a raw essentia algorithm would NOT be, and
    would fail every request after the first. Construction is cheap next to the analysis itself.
    """

    def extract(self, y, input_sr: int = TONIC_SR) -> float:
        from essentia.standard import TonicIndianArtMusic

        sig = np.asarray(y, dtype=np.float32)
        if input_sr != TONIC_SR:
            import librosa

            sig = librosa.resample(sig, orig_sr=input_sr, target_sr=TONIC_SR).astype(np.float32)
        algo = TonicIndianArtMusic(minTonicFrequency=TONIC_MIN_HZ, maxTonicFrequency=TONIC_MAX_HZ)
        try:
            return float(algo(sig))
        finally:
            del algo


def _extractors():
    """Import + instantiate the extractors ONCE, then reuse. The essentia import is the slow
    (~tens of s) one-time cost; reusing Melodia keeps every identify ~3.5s. Call warmup() at
    startup to pay it upfront. The tonic estimator is a thin stateless wrapper (see above: the
    underlying essentia algorithm must NOT be cached)."""
    global _MELODIA, _TONIC
    if _MELODIA is None:
        from essentia.standard import PredominantPitchMelodia

        _MELODIA = PredominantPitchMelodia(hopSize=MELODIA_HOP, sampleRate=TONIC_SR)
        _TONIC = _TonicEstimator()
    return _MELODIA, _TONIC


def _sa_picker():
    """The learned Sa picker (raaga_id.sa_pick), or None when models/sa_pick.json is absent. SA_PICK_PATH overrides
    the path. Loaded once."""
    if not _PICKER:
        _PICKER.append(sa_pick.load_default(os.environ.get("SA_PICK_PATH", sa_pick.DEFAULT_PATH)))
    return _PICKER[0]


def sa_picker_version():
    """Which Sa picker is serving (for /health), or None when Sa is Essentia's alone."""
    p = _sa_picker()
    return p.version if p is not None else None


def warmup() -> None:
    """Pre-load the extractors so the first identify isn't slow (call at demo startup)."""
    _extractors()
    _sa_picker()


def audio_to_features(audio, sr, max_seconds: float = INFER_SECONDS, max_windows: int = INFER_MAX_WINDOWS):
    """Raw mono audio -> (model-feature windows, tonic_hz, analysed_seconds, display_pcd, phrases).

    The model windows are windowed TDMS (D28), IDENTICAL to training via features.model_windows.
    display_pcd is the tonic-normalized pitch-class distribution over the whole analysed span —
    used ONLY for the learner panel's human-readable swara fingerprint, never by the model.
    analysed_seconds is how much audio (from 0:00) was actually fed to the model — capped at
    max_seconds — so the UI can tell the user exactly what it heard (D24: legible recognition).
    The tonic alone hears up to TONIC_SECONDS (more audio, a more reliable Sa; see config).
    phrases holds each window's swara phrases (cut from the same frames), which a model with
    swara chains scores alongside the TDMS.
    Returns ([], None, 0.0, None, []) when the tonic or pitch can't be estimated (no clear melody/drone).
    """
    import librosa

    melodia, tonic_algo = _extractors()
    full = np.asarray(audio, dtype=np.float32)
    if full.ndim > 1:
        full = full.mean(axis=1).astype(np.float32)
    # The tonic hears up to TONIC_SECONDS, the melody up to max_seconds: Sa accuracy keeps rising
    # with length long after the melody analysis has enough. Trim before resampling, so a long
    # upload is not resampled in full only to be thrown away.
    span = max(TONIC_SECONDS, max_seconds or 0) if max_seconds else None
    if span:
        full = full[: int(span * sr)]
    if sr != TONIC_SR:
        full = librosa.resample(full, orig_sr=sr, target_sr=TONIC_SR).astype(np.float32)
    y = full[: int(max_seconds * TONIC_SR)] if max_seconds else full
    if y.size < int(MIN_CLIP_SECONDS * TONIC_SR):
        return [], None, 0.0, None, []
    analysed_seconds = y.size / TONIC_SR

    # On a tonic failure return the REAL analysed_seconds (not 0.0). Callers distinguish the three
    # no-window outcomes from the triple alone, with no extra return value:
    #   secs == 0            -> too_short (returned above)
    #   tonic is None        -> tonic_failed (the estimator threw or gave <=0)
    #   tonic is not None    -> no_windows (the voiced-fraction junk gate dropped everything)
    # Before this, every early failure reported 0.0 and the three were indistinguishable in
    # telemetry, which is why our biggest production failure mode was unreadable.
    try:
        tonic = float(tonic_algo.extract(full, input_sr=TONIC_SR))
    except Exception:  # noqa: BLE001 — essentia raises "No peak locations" on unclear audio
        return [], None, analysed_seconds, None, []
    if not tonic or tonic <= 0:
        return [], None, analysed_seconds, None, []

    f0, _ = melodia(y)
    # Essentia's Sa is right most of the time; when it is not, it has usually taken Pa, Ma or Ga for Sa. The
    # learned picker reads the drone (the same audio the tonic heard) and the melody around each of those four
    # candidates and keeps the most likely (raaga_id.sa_pick).
    # The drone is read from the tonic's audio, up to the longest span the picker was trained on. If the step
    # fails, Essentia's Sa stands, as it did before the picker existed.
    picker = _sa_picker()
    if picker is not None:
        try:
            peaks = sa_pick.salience_peaks(full[: int(sa_pick.MAX_SECONDS * TONIC_SR)])
            tonic, _ = picker.pick(tonic, f0, sa_pick.histograms(*peaks))
        except Exception:  # noqa: BLE001
            log.warning("Sa picker failed; keeping Essentia's Sa", exc_info=True)
    times = np.arange(len(f0)) * MELODIA_HOP / TONIC_SR
    # Overlap windows at inference (hop < window) so a short clip still yields several to average.
    windows, phrases = features.model_windows(times, f0, tonic, max_windows=max_windows,
                                              hop_s=TDMS_HOP_S / 2, phrases=True)
    display_pcd = features.pitch_class_histogram(f0, tonic, n_bins=PCD_BINS)
    return windows, sa_pick.in_range(tonic), analysed_seconds, display_pcd, phrases


def priming_clip(seconds: float = 36.0, sa_hz: float = 146.8, seed: int = 0) -> np.ndarray:
    """A synthetic tanpura-plus-voice clip, used only to warm a cold recognizer.

    The first real clip after a cold start pays one-time costs (model load, the essentia import,
    first-call compilation in the pitch, tonic and TDMS path). Running this through the pipeline
    pays them in the background instead of while a visitor waits. It needs a drone, so the tonic
    is found, and a voiced melody longer than one TDMS window, so the classifier runs too.
    """
    sr = TONIC_SR
    t = np.arange(int(seconds * sr)) / sr
    rng = np.random.default_rng(seed)
    drone = np.zeros_like(t)
    for f0, amp in ((sa_hz / 2, 0.5), (sa_hz * 1.5, 0.35), (sa_hz, 0.4)):       # Sa, Pa, Sa
        for h in range(1, 6):
            drone += amp / h * np.sin(2 * np.pi * f0 * h * t + rng.uniform(0, 2 * np.pi))
    scale = (0, 2, 4, 5, 7, 9, 11, 12, 11, 9, 7, 5, 4, 2)                           # a plain scale
    note_len = 1.2
    idx = (t // note_len).astype(int) % len(scale)
    freq = sa_hz * 2.0 ** (np.asarray(scale)[idx] / 12.0)
    freq = freq * (1 + 0.004 * np.sin(2 * np.pi * 5.5 * t))                      # gentle gamaka
    phase = 2 * np.pi * np.cumsum(freq) / sr
    voice = sum(np.sin(h * phase) / h for h in range(1, 5))
    y = 0.35 * drone / np.abs(drone).max() + 0.65 * voice / np.abs(voice).max()
    return (0.8 * y / np.abs(y).max()).astype(np.float32)
