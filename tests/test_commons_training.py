"""Contributions train the model: each pulled clip becomes training windows (and swara phrases) under
its raaga's class, clean only, and never enters the held-out set the model is judged on.

    python -m pytest tests/test_commons_training.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from raaga_id import config, data, features, pitch_extract  # noqa: E402
from tools import train_dual as T  # noqa: E402


def _manifest(tmp_path: Path) -> Path:
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio" / "a.webm").write_bytes(b"x")
    m = tmp_path / "manifest.jsonl"
    m.write_text(json.dumps({"id": 7, "raaga": "Tōḍi", "tradition": "carnatic", "audio_path": "audio/a.webm"}) + "\n")
    return m


def test_a_contribution_is_analysed_as_training_sees_a_track_and_keeps_its_phrases(tmp_path, monkeypatch):
    seen = {}
    sr = pitch_extract.TONIC_SR
    monkeypatch.setattr(features, "load_audio", lambda p, sr=sr, duration=None: np.zeros(300 * sr, np.float32))

    def fake(y, sr, **kw):
        seen.update(kw)
        return [np.ones(3), np.ones(3)], 140.0, 300.0, None, [["p1"], ["p2"]]
    monkeypatch.setattr(pitch_extract, "audio_to_features", fake)
    clip, = data.iter_commons_clips(_manifest(tmp_path))
    # the whole clip up to the training cap (20 windows), not just the 150 s a live listen hears
    assert seen == {"max_seconds": config.TDMS_MAX_WINDOWS * config.TDMS_WINDOW_S,
                    "max_windows": config.TDMS_MAX_WINDOWS}
    assert clip.track_id == "commons:7" and len(clip.windows) == 2 and clip.phrases == [["p1"], ["p2"]]


def _cache():
    return {"X": np.arange(12, dtype=np.float32).reshape(4, 3),
            "y": np.array(["Tōḍi", "Tōḍi", "Rāgēśrī", "Lathangi"]),
            "trad": np.array(["carnatic", "carnatic", "hindustani", "carnatic"]),
            "groups": np.array(["commons:16", "commons:16", "commons:21", "commons:3"])}


def test_commons_rows_take_the_class_of_their_tradition_and_skip_unknown_raagas():
    classes = ["Rāgēśrī (Hindustani)", "Tōḍi (Carnatic)", "Tōḍī (Hindustani)"]
    X, yi, groups = T.commons_rows(_cache(), classes)
    assert yi.tolist() == [1, 1, 0]                       # Todi is the Carnatic Todi, not the Hindustani one
    assert groups.tolist() == ["commons:16", "commons:16", "commons:21"]
    assert X.shape == (3, 3)


def test_contributions_train_clean_only_and_never_join_the_held_out_tracks():
    X = np.ones((6, 3), np.float32)
    yi = np.array([0, 0, 1, 1, 0, 1])
    tr = np.array([0, 1, 2, 3])
    cX, cy = np.full((2, 3), 7, np.float32), np.array([1, 1])
    Xtr, ytr = T.training_set(X, yi, tr, (cX, cy), augment=True, degrade_fn=lambda a: a * 0)
    # clean train + one degraded copy + the contributions, once and clean (augmenting real audio regressed)
    assert Xtr.shape == (10, 3) and ytr.tolist() == [0, 0, 1, 1, 0, 0, 1, 1, 1, 1]
    assert (Xtr[-2:] == 7).all() and (Xtr[4:8] == 0).all()
    Xtr, ytr = T.training_set(X, yi, tr, None, augment=False)
    assert Xtr.shape == (4, 3)


def test_the_swara_chains_get_the_same_contributions_as_the_surfaces(tmp_path, monkeypatch):
    import pickle

    from tools import train_swara as S
    cache, phr = tmp_path / "c.npz", tmp_path / "c.pkl"
    np.savez(cache, **_cache())
    phr.write_bytes(pickle.dumps([[[1, 2]], [[2, 3]], [[3, 4]], [[4, 5]]]))
    monkeypatch.setattr(S, "COMMONS_CACHE", cache)
    monkeypatch.setattr(S, "COMMONS_PHRASES", phr)
    ph, yi = S.commons_phrases(["Rāgēśrī (Hindustani)", "Tōḍi (Carnatic)"])
    assert [w[0].tolist() for w in ph] == [[1, 2], [2, 3], [3, 4]] and yi == [1, 1, 0]   # Lathangi dropped
    monkeypatch.setattr(S, "COMMONS_PHRASES", tmp_path / "none.pkl")
    assert S.commons_phrases(["Tōḍi (Carnatic)"]) == ([], [])
