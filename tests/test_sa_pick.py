"""The learned Sa picker (raaga_id.sa_pick).

    python tests/test_sa_pick.py

Essentia's tonic estimate T is usually right; when it is wrong, the true Sa is almost always T+5, T+7 or T+8
semitones. The picker reads the drone (a histogram of the strongest pitches in every frame) and the melody around
each of the four candidates, and a small linear model picks one. These tests need no essentia: the histogram is
built from given peaks, and the picker from a hand-made model.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pytest

from raaga_id import pitch_extract as pe
from raaga_id import sa_pick as sp


def _bin(hz):
    return int(round(1200 * np.log2(hz / sp.REF_HZ) / sp.BIN_CENTS))


def _peaks(hz_list, frames=200):
    """Every frame holds the same peaks, strongest first; unused slots are -1."""
    bins = np.full((frames, sp.PEAKS_PER_FRAME), -1, np.int32)
    sals = np.zeros((frames, sp.PEAKS_PER_FRAME), np.float32)
    for k, hz in enumerate(hz_list):
        bins[:, k] = _bin(hz)
        sals[:, k] = 1.0 / (k + 1)
    return bins, sals


def _picker(coef, mean=None, scale=None, intercept=0.0):
    coef = np.asarray(coef, float)
    return sp.SaPicker(mean=np.zeros_like(coef) if mean is None else mean,
                       scale=np.ones_like(coef) if scale is None else scale,
                       coef=coef, intercept=intercept, version="test")


def test_the_candidates_are_the_usual_mistakes():
    assert sp.POSITIONS == (0, 5, 7, 8)          # T, and the true Sa when T sat on Pa, Ma or Ga


def test_the_settings_match_the_tonic_estimator():
    assert (sp.TONIC_MIN_HZ, sp.TONIC_MAX_HZ) == (pe.TONIC_MIN_HZ, pe.TONIC_MAX_HZ)
    assert sp.MELODIA_HOP == pe.MELODIA_HOP and sp.SR == pe.TONIC_SR


def test_histograms_peak_at_the_drone_and_ignore_empty_slots():
    bins, sals = _peaks([146.8, 220.0])
    bins[:, 2:] = -1
    count, weighted = sp.histograms(bins, sals)
    assert count.shape == weighted.shape == (sp.NBINS,)
    assert count.max() == pytest.approx(1.0) and weighted.max() == pytest.approx(1.0)
    assert weighted[_bin(146.8)] == pytest.approx(1.0)          # the drone's own bin is at the top
    assert weighted[_bin(220.0)] == pytest.approx(0.5)          # half the salience, half the height


def test_drone_features_see_the_fifth_and_the_octave_above_the_right_sa():
    sa = 146.8
    hists = sp.histograms(*_peaks([sa, sa * 1.5, sa * 2]))
    f = np.asarray(sp.drone_features(hists, sa))
    at = dict(zip(sp.OFFSETS, f[: len(sp.OFFSETS)]))
    assert at[0] > 0.5 and at[7] > 0.5 and at[12] > 0.5
    assert at[1] == 0 and at[6] == 0


def test_candidate_features_have_one_row_per_candidate():
    f0 = np.full(5000, 200.0)
    X = sp.candidate_features(f0, sp.histograms(*_peaks([146.8])), 146.8)
    assert X.shape == (len(sp.POSITIONS), sp.N_FEATURES)
    assert np.isfinite(X).all()
    assert (X[:, -len(sp.POSITIONS):] == np.eye(len(sp.POSITIONS))).all()   # position one-hot comes last


def test_scores_are_the_standardised_features_dotted_with_the_weights():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(4, sp.N_FEATURES))
    mean, scale, coef = rng.normal(size=sp.N_FEATURES), rng.uniform(0.5, 2, sp.N_FEATURES), rng.normal(size=sp.N_FEATURES)
    p = _picker(coef, mean, scale, intercept=0.3)
    assert np.allclose(p.scores(X), ((X - mean) / scale) @ coef + 0.3)


def test_the_picker_returns_the_best_scoring_candidate():
    coef = np.zeros(sp.N_FEATURES)
    coef[-len(sp.POSITIONS) + 2] = 5.0             # always favour position 2, T + 7 semitones
    sa, pos = _picker(coef).pick(146.8, np.full(5000, 200.0), sp.histograms(*_peaks([146.8])))
    assert pos == 7 and sa == pytest.approx(146.8 * 2 ** (7 / 12))


def test_a_model_of_the_wrong_size_is_refused():
    with pytest.raises(ValueError):
        _picker(np.zeros(sp.N_FEATURES - 1))


def test_a_model_round_trips_through_json(tmp_path):
    rng = np.random.default_rng(1)
    p = _picker(rng.normal(size=sp.N_FEATURES), rng.normal(size=sp.N_FEATURES),
                rng.uniform(0.5, 2, sp.N_FEATURES), intercept=-0.2)
    path = tmp_path / "sa_pick.json"
    p.save(path)
    q = sp.SaPicker.load(path)
    X = rng.normal(size=(4, sp.N_FEATURES))
    assert np.allclose(p.scores(X), q.scores(X)) and q.version == "test"
    assert json.loads(path.read_text())["n_features"] == sp.N_FEATURES


def test_no_model_file_means_no_picker(tmp_path):
    assert sp.load_default(tmp_path / "missing.json") is None


def _stub_pipeline(monkeypatch, picker, seconds=40, fail=False, tonic=146.8):
    class Tonic:
        def extract(self, y, input_sr):
            return tonic

    def melodia(y):
        return np.full(y.size // pe.MELODIA_HOP, 220.0, dtype=np.float32), None

    seen = {}

    def model_windows(times, f0, tonic, **kw):
        seen["tonic"] = tonic
        return [], []

    def salience_peaks(y, sr=sp.SR):
        if fail:
            raise RuntimeError("essentia: no peaks")
        seen["drone_s"] = y.size / sr
        return _peaks([146.8])

    monkeypatch.setattr(pe, "_extractors", lambda: (melodia, Tonic()))
    monkeypatch.setattr(pe, "_sa_picker", lambda: picker)
    monkeypatch.setattr(sp, "salience_peaks", salience_peaks)
    monkeypatch.setattr(pe.features, "model_windows", model_windows)
    out = pe.audio_to_features(np.zeros(int(seconds * pe.TONIC_SR), dtype=np.float32), pe.TONIC_SR)
    return seen, out


def test_the_pipeline_reads_the_melody_in_the_picked_sa(monkeypatch):
    coef = np.zeros(sp.N_FEATURES)
    coef[-len(sp.POSITIONS) + 1] = 5.0             # position 1, T + 5 semitones
    seen, (_, tonic, _, _, _) = _stub_pipeline(monkeypatch, _picker(coef))
    want = 146.8 * 2 ** (5 / 12)
    assert seen["tonic"] == pytest.approx(want) and tonic == pytest.approx(want)


def _favour(j):
    coef = np.zeros(sp.N_FEATURES)
    coef[-len(sp.POSITIONS) + j] = 5.0
    return _picker(coef)


def test_the_drone_is_read_from_the_tonics_audio_up_to_what_training_saw(monkeypatch):
    seen, _ = _stub_pipeline(monkeypatch, _favour(0), seconds=40)
    assert seen["drone_s"] == 40                   # a live listen: all of it, as the tonic heard
    seen, _ = _stub_pipeline(monkeypatch, _favour(0), seconds=400)
    assert seen["drone_s"] == sp.MAX_SECONDS       # a long upload: no more than the training spans


def test_a_picker_failure_keeps_essentias_sa(monkeypatch):
    seen, (_, tonic, _, _, _) = _stub_pipeline(monkeypatch, _favour(1), fail=True)
    assert tonic == 146.8 and seen["tonic"] == 146.8


def test_a_sa_is_moved_by_octaves_into_the_search_range():
    assert sp.in_range(146.8) == 146.8
    assert sp.in_range(571.4) == pytest.approx(285.7) and sp.in_range(60.0) == 120.0


def test_a_picked_sa_above_the_range_is_analysed_as_picked_and_shown_in_range(monkeypatch):
    """The swara phrases keep each note's octave, so halving the Sa would change the answer: only the shown Sa moves."""
    seen, (_, tonic, _, _, _) = _stub_pipeline(monkeypatch, _favour(3), tonic=360.0)
    assert seen["tonic"] == pytest.approx(360.0 * 2 ** (8 / 12))
    assert tonic == pytest.approx(360.0 * 2 ** (8 / 12) / 2)


def test_without_a_picker_the_pipeline_keeps_essentias_sa(monkeypatch):
    seen, (_, tonic, _, _, _) = _stub_pipeline(monkeypatch, None)
    assert seen["tonic"] == 146.8 and tonic == 146.8


def test_the_shipped_model_matches_the_features():
    path = sp.DEFAULT_PATH
    if not path.exists():
        pytest.skip("models/sa_pick.json not built (python -m tools.train_sa_pick fit)")
    p = sp.SaPicker.load(path)
    assert p.coef.size == sp.N_FEATURES and p.version


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
