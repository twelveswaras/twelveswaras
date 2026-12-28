"""The learned Sa picker: chooses Sa among Essentia's estimate T and the three notes it is most often mistaken for.

Essentia's TonicIndianArtMusic finds Sa from the drone, but its last step is a fixed decision tree over the five
tallest pitch-histogram peaks, tuned on clean concert audio. On phone-like audio (echo, noise, a thin speaker) it is
right about 77% of the time at 60 s, and when it is wrong the true Sa is almost always T+5, T+7 or T+8 semitones
(it took Pa, Ma or Ga for Sa). A wrong Sa reads the whole melody in the wrong key, so the raaga answer is wrong
with confidence.

This module rebuilds the same drone histogram (Essentia's pitch salience peaks, the strongest five pitches in every
frame of the mix, drone included), reads it around each of the four candidates (what sits a fifth, a fourth and an
octave above and below), adds the melody's pitch histogram folded on that candidate, and lets a small linear model
pick. Trained on phone-like and clean copies of the IAMRRD training tracks (tools/train_sa_pick). It picks the
right Sa 0.91 of the time against 0.77 (grouped cross-validation, phone-like, 60 s). Through the production pipeline
it raised the live model's top-1 on the 196 held-out recordings from 104 to 114 (phone-like, 60 s), 131 to 152
(phone-like, 150 s) and 155 to 167 (clean, 150 s); the 80 real-world clips stayed at 57 (benchmark/leaderboard.md).

Inference needs only numpy (and essentia for salience_peaks); the model is plain JSON, never a pickle.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .config import MODELS_DIR

POSITIONS = (0, 5, 7, 8)          # semitones above T: T itself, then the true Sa if T sat on Pa, Ma or Ga
SR = 44100
MELODIA_HOP = 128                 # the melody pitch's hop (pitch_extract)
TONIC_MIN_HZ, TONIC_MAX_HZ = 100.0, 375.0     # Essentia's Sa search range (pitch_extract)
MAX_SECONDS = 150                 # the drone is read from at most this much audio: the longest span it was trained on

# Drone histogram: Essentia's pitch salience peaks, 10-cent bins from 55 Hz over five octaves.
FRAME, HOP = 2048, 512
REF_HZ, BIN_CENTS, NBINS = 55.0, 10, 600
PEAKS_PER_FRAME = 5
SMOOTH_BINS = 5
OFFSETS = tuple(range(-12, 25))   # semitones around a candidate: an octave below to two octaves above
LOOK_BINS = 3                     # a reading takes the tallest bin within +-30 cents

# Melody histogram (24 bins of 50 cents over the octave, all voiced frames and steady ones).
STEADY_FRAMES = 35                # ~100 ms of melody frames
STEADY_MAX_CENTS = 15.0

N_DRONE = 2 * (len(OFFSETS) + 2)
N_MELODY = 48
N_FEATURES = N_DRONE + N_MELODY + 1 + len(POSITIONS)
DEFAULT_PATH = MODELS_DIR / "sa_pick.json"


def salience_peaks(y, sr: int = SR):
    """Per frame, the PEAKS_PER_FRAME strongest pitch-salience peaks: (bins int32 [n, k], -1 = none; saliences)."""
    import essentia.standard as es

    if sr != SR:
        raise ValueError(f"salience_peaks expects {SR} Hz audio")
    y = np.asarray(y, dtype=np.float32)
    win, spec = es.Windowing(type="hann", size=FRAME), es.Spectrum(size=FRAME)
    peaks = es.SpectralPeaks(orderBy="magnitude", magnitudeThreshold=1e-5, minFrequency=40, maxFrequency=5000,
                             maxPeaks=100, sampleRate=SR)
    sal = es.PitchSalienceFunction()
    salpk = es.PitchSalienceFunctionPeaks(minFrequency=REF_HZ, maxFrequency=REF_HZ * 2 ** (NBINS * BIN_CENTS / 1200))
    n = max(0, 1 + (y.size - FRAME) // HOP)
    bins = np.full((n, PEAKS_PER_FRAME), -1, np.int32)
    sals = np.zeros((n, PEAKS_PER_FRAME), np.float32)
    for i, frame in enumerate(es.FrameGenerator(y, frameSize=FRAME, hopSize=HOP, startFromZero=True)):
        if i >= n:
            break
        f, m = peaks(spec(win(frame)))
        if len(f) == 0:
            continue
        b, s = salpk(sal(f, m))
        if len(b):
            order = np.argsort(s)[::-1][:PEAKS_PER_FRAME]
            bins[i, : order.size] = np.asarray(b)[order]
            sals[i, : order.size] = np.asarray(s)[order]
    return bins, sals


def histograms(bins, sals):
    """The drone histogram twice, by count and by salience, each smoothed and scaled to a tallest bin of 1."""
    bins = np.asarray(bins)[:, :PEAKS_PER_FRAME]
    sals = np.asarray(sals, dtype=float)[:, :PEAKS_PER_FRAME]
    ok = (bins >= 0) & (bins < NBINS)
    k = np.ones(SMOOTH_BINS) / SMOOTH_BINS
    out = []
    for w in (None, sals[ok]):
        h = np.convolve(np.bincount(bins[ok].astype(int), weights=w, minlength=NBINS)[:NBINS], k, "same")
        out.append(h / (h.max() + 1e-12))
    return out


def _bin_of(hz: float) -> float:
    return 1200 * np.log2(hz / REF_HZ) / BIN_CENTS


_LO, _HI = int(_bin_of(TONIC_MIN_HZ)), int(_bin_of(TONIC_MAX_HZ))


def drone_features(hists, c_hz: float) -> list[float]:
    """Each histogram read at every offset around the candidate, then how tall the candidate is next to the
    tallest peak in the Sa range, and how many bins in that range stand taller."""
    cb = _bin_of(c_hz)
    feats: list[float] = []
    for h in hists:
        for k in OFFSETS:
            x = int(round(cb + 100 / BIN_CENTS * k))
            feats.append(float(h[max(x - LOOK_BINS, 0): x + LOOK_BINS + 1].max()) if 0 <= x < NBINS else 0.0)
        x = int(round(cb))
        local = float(h[max(x - LOOK_BINS, 0): x + LOOK_BINS + 1].max()) if 0 <= x < NBINS else 0.0
        feats += [local / (h[_LO:_HI].max() + 1e-12), float(np.sum(h[_LO:_HI] > local + 1e-9))]
    return feats


def steady_mask(f0):
    """Melody frames inside a steady note: ~100 ms of voiced pitch that moves less than 15 cents."""
    f0 = np.asarray(f0, dtype=float)
    v = f0 > 0
    cents = np.where(v, 1200 * np.log2(np.where(v, f0, 1.0) / 100.0), 0.0)
    k = np.ones(STEADY_FRAMES)
    n = np.convolve(v.astype(float), k, "same")
    s1 = np.convolve(cents, k, "same")
    s2 = np.convolve(cents ** 2, k, "same")
    var = s2 / STEADY_FRAMES - (s1 / STEADY_FRAMES) ** 2
    return v & (n == STEADY_FRAMES) & (var < STEADY_MAX_CENTS ** 2)


def melody_features(f0, sa: float, steady=None):
    """The melody's pitch-class histogram (50-cent bins) folded on this Sa: all voiced frames, then steady ones."""
    f0 = np.asarray(f0, dtype=float)
    v = f0 > 0
    steady = steady_mask(f0) if steady is None else steady
    cents = 1200 * np.log2(np.where(v, f0, 1.0) / sa)
    b = (np.floor(((cents + 25) % 1200) / 50)).astype(int)
    h_all = np.bincount(b[v], minlength=24) / max(v.sum(), 1)
    h_st = np.bincount(b[steady], minlength=24) / max(steady.sum(), 1)
    return np.concatenate([h_all, h_st])


def candidate_features(f0, hists, tonic: float):
    """One row per candidate: drone readings, melody histogram, register, position one-hot (last)."""
    st = steady_mask(f0)
    rows = []
    for j, p in enumerate(POSITIONS):
        c = tonic * 2 ** (p / 12)
        rows.append(drone_features(hists, c) + melody_features(f0, c, st).tolist()
                    + [float(np.log2(c / 150))] + [float(j == i) for i in range(len(POSITIONS))])
    return np.array(rows)


def in_range(hz: float) -> float:
    """The same Sa moved by octaves into the search range, for showing to a visitor. Only for display: the swara
    phrases record the octave of each note, so the melody is analysed in the Sa as picked."""
    while hz >= TONIC_MAX_HZ:
        hz /= 2
    while hz < TONIC_MIN_HZ:
        hz *= 2
    return hz


class SaPicker:
    """A linear score per candidate on standardised features; the highest wins."""

    def __init__(self, mean, scale, coef, intercept: float, version: str, **meta):
        self.mean, self.scale, self.coef = (np.asarray(a, dtype=float) for a in (mean, scale, coef))
        if not (self.mean.size == self.scale.size == self.coef.size == N_FEATURES):
            raise ValueError(f"Sa picker model has {self.coef.size} features, the code builds {N_FEATURES}")
        self.intercept, self.version, self.meta = float(intercept), version, meta

    def scores(self, X):
        return ((np.asarray(X, dtype=float) - self.mean) / self.scale) @ self.coef + self.intercept

    def pick(self, tonic: float, f0, hists):
        """(Sa in Hz, semitones it sits above Essentia's T)."""
        j = int(np.argmax(self.scores(candidate_features(f0, hists, tonic))))
        return tonic * 2 ** (POSITIONS[j] / 12), POSITIONS[j]

    def save(self, path) -> None:
        Path(path).write_text(json.dumps({
            "version": self.version, "positions": list(POSITIONS), "n_features": N_FEATURES,
            "mean": self.mean.tolist(), "scale": self.scale.tolist(), "coef": self.coef.tolist(),
            "intercept": self.intercept, **self.meta}, indent=1))

    @classmethod
    def load(cls, path):
        d = json.loads(Path(path).read_text())
        if tuple(d.pop("positions")) != POSITIONS:
            raise ValueError("Sa picker model was trained on other candidate positions")
        d.pop("n_features")
        return cls(**d)


def load_default(path=DEFAULT_PATH):
    """The shipped picker, or None when its file is absent (the recogniser then keeps Essentia's Sa)."""
    path = Path(path)
    return SaPicker.load(path) if path.exists() else None
