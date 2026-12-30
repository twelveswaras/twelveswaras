"""Train the learned Sa picker (raaga_id.sa_pick) on the IAMRRD training tracks.

    python -m tools.train_sa_pick tracks            # main env: the training split, as the shipped model's
    python -m tools.train_sa_pick cache [--jobs 12] # inference env: drone peaks, pitch and Essentia's Sa (~15 min)
    python -m tools.train_sa_pick fit               # either env: grouped CV report, then models/sa_pick.json

Each training track is read twice, clean and as a phone-like copy (room echo, pink noise at 10 dB, a 200 to 6000 Hz
band; one fixed seed per track), each at 30, 60 and 150 s from the start. Essentia's Sa on that span gives four
candidates (T, T+5, T+7, T+8); the one within 50 cents of the annotated Sa, or an octave from it, is the right
answer. Spans where none is right are left out. The model is a standardised logistic regression (C = 1, balanced),
saved as plain JSON.

Only the training split is used (tools/train_dual.load_split, scikit-learn 1.9 in the main env: the inference env's
1.5 splits differently, so `tracks` runs in the main env and writes the list). The held-out quarter stays unseen,
so the 28 Dec trial's held-out results (reports/trials/2026-12-sa/sa_pick_preregistration.md) still measure it.

The cache holds one npz per (track, condition) in data/sa_pick/cache; a file that exists is skipped, so a stopped
run resumes and a finished one does no new work. IAMRRD audio is copyrighted: the cache stays on this machine.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import zlib
from pathlib import Path

import numpy as np

from raaga_id import sa_pick as sp
from raaga_id.config import MODELS_DIR, ROOT

WORK = ROOT / "data" / "sa_pick"
TRACKS = WORK / "tracks.json"
CACHE = WORK / "cache"
LENGTHS = (30, 60, sp.MAX_SECONDS)        # the longest is the most the picker reads in production
CONDITIONS = ("clean", "phone")
TOLERANCE_CENTS = 50.0
FOLDS = 5


def phone_like(y, seed: int):
    """Room reverb (RT60 0.5 s) + pink noise at 10 dB SNR + a 200 to 6000 Hz band. Deterministic per seed."""
    from scipy.signal import butter, fftconvolve, sosfilt

    y = np.asarray(y, dtype=np.float64)
    rng = np.random.default_rng(seed)
    t = np.arange(int(0.8 * sp.SR)) / sp.SR
    ir = rng.standard_normal(t.size) * np.exp(-6.9 * t / 0.5)
    ir[0] = 1.0
    wet = fftconvolve(y, ir)[: y.size]
    y = 0.6 * y / (np.abs(y).max() + 1e-9) + 0.4 * wet / (np.abs(wet).max() + 1e-9)
    white = np.fft.rfft(rng.standard_normal(y.size))
    pink = np.fft.irfft(white / np.sqrt(np.maximum(np.arange(white.size), 1)), n=y.size)
    pink *= np.sqrt(np.mean(y ** 2) / (np.mean(pink ** 2) + 1e-12)) / np.sqrt(10)
    y = sosfilt(butter(4, [200, 6000], btype="band", fs=sp.SR, output="sos"), y + pink)
    return (y / (np.abs(y).max() + 1e-9)).astype(np.float32)


def true_position(tonic: float, sa_ann: float):
    """Index into sp.POSITIONS of the candidate that is the annotated Sa (or its octave), else None."""
    for j, p in enumerate(sp.POSITIONS):
        c = 1200 * math.log2(tonic * 2 ** (p / 12) / sa_ann) % 1200
        if min(c, 1200 - c) <= TOLERANCE_CENTS:
            return j
    return None


def fit(X, y, version: str, **meta):
    """(SaPicker, the sklearn pipeline it was read from)."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    clf = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, class_weight="balanced", max_iter=5000))
    clf.fit(X, y)
    sc, lr = clf[0], clf[1]
    return sp.SaPicker(mean=sc.mean_, scale=sc.scale_, coef=lr.coef_[0], intercept=float(lr.intercept_[0]),
                       version=version, **meta), clf


# ---------- tracks (main env) ----------
def cmd_tracks(_a) -> None:
    from tools.train_dual import load_split

    site, audio, feat = (ROOT / "data/iamrrd_audio/site_features", ROOT / "data/iamrrd_audio/RagaDataset",
                         ROOT / "data/compmusic_raga/RagaDataset")
    _, _, groups, _, classes, yi, _, te = load_split()
    label = {g: classes[i] for g, i in zip(groups.tolist(), yi.tolist())}
    held = set(groups[te].tolist())
    out = []
    for f in sorted(site.rglob("*.npz")):
        rel = f.relative_to(site)
        trad = rel.parts[0]
        g = f"{rel.parts[2]}.{rel.parts[-2]}" if trad == "Carnatic" else f.stem
        if g in held or g not in label:
            continue
        inner = rel.relative_to(trad)
        mp3, tonic = audio / trad / "audio" / inner.with_suffix(".mp3"), feat / trad / "features" / inner.with_suffix(".tonic")
        if mp3.exists() and tonic.exists():
            out.append({"group": g, "raaga": label[g], "audio": str(mp3.relative_to(ROOT)),
                        "sa_ann": float(tonic.read_text().split()[0])})
    WORK.mkdir(parents=True, exist_ok=True)
    TRACKS.write_text(json.dumps(out, ensure_ascii=False, indent=0))
    print(f"{len(out)} training tracks -> {TRACKS.relative_to(ROOT)}", flush=True)


# ---------- cache (inference env) ----------
def _item_path(i: int, cond: str) -> Path:
    return CACHE / f"{i:04d}_{cond}.npz"


def save_item(path: Path, y, meta: dict) -> None:
    """What the picker needs from one recording: pitch, drone peaks, and Essentia's Sa on each span."""
    from raaga_id import pitch_extract

    melodia, tonic = pitch_extract._extractors()
    sa_est = {}
    for L in LENGTHS:
        try:
            v = float(tonic.extract(y[: L * sp.SR], input_sr=sp.SR))
            sa_est[str(L)] = v if v > 0 else None
        except Exception:  # noqa: BLE001 - essentia raises on unclear audio, as in production
            sa_est[str(L)] = None
    f0 = np.asarray(melodia(y)[0], dtype=np.float32)
    bins, sals = sp.salience_peaks(y)
    tmp = path.with_name(path.stem + ".part.npz")
    np.savez(tmp, f0=f0, bins=bins, sals=sals, meta=json.dumps(meta | {"sa_est": sa_est}, ensure_ascii=False))
    tmp.rename(path)


def _cache_one(job):
    import librosa

    i, t, cond = job
    path = _item_path(i, cond)
    if path.exists():
        return path, 0.0
    t0 = time.time()
    y = librosa.load(str(ROOT / t["audio"]), sr=sp.SR, mono=True, duration=max(LENGTHS))[0].astype(np.float32)
    if cond == "phone":
        y = phone_like(y, 1000 + zlib.crc32(t["group"].encode()) % 100000)
    save_item(path, y, {"group": t["group"], "raaga": t["raaga"], "sa_ann": t["sa_ann"], "cond": cond})
    return path, time.time() - t0


def cmd_cache(a) -> None:
    from multiprocessing import Pool

    os.environ.setdefault("OMP_NUM_THREADS", "1")
    tracks = json.loads(TRACKS.read_text())
    CACHE.mkdir(parents=True, exist_ok=True)
    for stale in CACHE.glob("*.part.npz"):
        stale.unlink()
    todo = [(i, t, c) for i, t in enumerate(tracks) for c in CONDITIONS if not _item_path(i, c).exists()]
    print(f"{len(tracks)} tracks, {len(todo)} items to do", flush=True)
    t0 = time.time()
    with Pool(a.jobs) as pool:
        for k, (path, dt) in enumerate(pool.imap_unordered(_cache_one, todo), 1):
            if k % 20 == 0 or k == len(todo):
                eta = (time.time() - t0) / k * (len(todo) - k) / 60
                print(f"[{k}/{len(todo)}] {path.name} {dt:.0f}s (eta {eta:.0f} min)", flush=True)
    print("cache done", flush=True)


# ---------- fit ----------
def examples(folders=None):
    """(X [cases * 4, F], y, case groups, case conditions, case lengths, case truth positions)."""
    X, groups, conds, lengths, truth = [], [], [], [], []
    for path in [p for d in (folders or [CACHE]) for p in sorted(d.glob("*.npz"))]:
        if path.name.endswith(".part.npz"):
            continue
        d = np.load(path)
        meta = json.loads(str(d["meta"]))
        f0, bins, sals = d["f0"].astype(float), d["bins"], d["sals"]
        for L in LENGTHS:
            T = meta["sa_est"].get(str(L))
            j = true_position(T, meta["sa_ann"]) if T else None
            if j is None:
                continue
            n = int(L * sp.SR / sp.HOP)
            X.append(sp.candidate_features(f0[: int(L * sp.SR / sp.MELODIA_HOP)],
                                           sp.histograms(bins[:n], sals[:n]), T))
            groups.append(meta["group"])
            conds.append(meta["cond"])
            lengths.append(L)
            truth.append(j)
    k = len(sp.POSITIONS)
    y = np.concatenate([np.arange(k) == j for j in truth])
    return np.vstack(X), y, np.array(groups), np.array(conds), np.array(lengths), np.array(truth)


def cmd_fit(_a) -> None:
    from sklearn.model_selection import GroupKFold

    X, y, groups, conds, lengths, truth = examples()
    k = len(sp.POSITIONS)
    rows = lambda cases: (cases[:, None] * k + np.arange(k)).ravel()  # noqa: E731
    print(f"{len(truth)} spans from {len(set(groups))} tracks", flush=True)
    pick = np.zeros(len(truth), int)
    for tr, te in GroupKFold(n_splits=FOLDS).split(truth, groups=groups):
        _, clf = fit(X[rows(tr)], y[rows(tr)], version="cv")
        pick[te] = clf.decision_function(X[rows(te)]).reshape(len(te), k).argmax(1)
    cv = {}
    for cond in CONDITIONS:
        for L in LENGTHS:
            m = (conds == cond) & (lengths == L)
            cv[f"{cond}_{L}s"] = {"n": int(m.sum()), "always_T": round(float(np.mean(truth[m] == 0)), 3),
                                  "picker": round(float(np.mean(pick[m] == truth[m])), 3)}
            print(f"  {cond:5s} {L:3d} s  n={m.sum():4d}  always-T {cv[f'{cond}_{L}s']['always_T']:.3f}  "
                  f"picker {cv[f'{cond}_{L}s']['picker']:.3f}", flush=True)
    picker, _ = fit(X, y, version=time.strftime("sa_pick-%Y-%m-%d"), trained_on="IAMRRD training split, clean and "
                    f"phone-like, {'/'.join(map(str, LENGTHS))} s", n_tracks=len(set(groups)), grouped_cv=cv)
    out = MODELS_DIR / "sa_pick.json"
    picker.save(out)
    print(f"saved {out.relative_to(ROOT)} ({picker.version})", flush=True)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tracks")
    c = sub.add_parser("cache")
    c.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    sub.add_parser("fit")
    a = ap.parse_args(argv)
    {"tracks": cmd_tracks, "cache": cmd_cache, "fit": cmd_fit}[a.cmd](a)


if __name__ == "__main__":
    main(sys.argv[1:])
