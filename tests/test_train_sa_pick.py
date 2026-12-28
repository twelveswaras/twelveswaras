"""Training the Sa picker (tools/train_sa_pick): the phone-like copies, the truth label and the fitted model.

    python tests/test_train_sa_pick.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pytest

from raaga_id import sa_pick as sp
from tools import train_sa_pick as T


def test_phone_copies_are_repeatable_and_differ_by_seed():
    y = np.sin(2 * np.pi * 220 * np.arange(sp.SR * 2) / sp.SR).astype(np.float32)
    a, b, c = T.phone_like(y, 1), T.phone_like(y, 1), T.phone_like(y, 2)
    assert a.shape == y.shape and np.isfinite(a).all() and np.abs(a).max() <= 1.0
    assert np.array_equal(a, b) and not np.array_equal(a, c)


def test_the_true_candidate_is_the_one_within_50_cents_or_an_octave():
    sa = 146.8
    assert T.true_position(sa, sa) == 0
    assert T.true_position(sa * 2 ** (-7 / 12), sa) == 2       # T sat on the Pa below: T + 7 is Sa
    assert T.true_position(sa * 2 ** (-5 / 12) * 2, sa) == 1   # an octave away still counts
    assert T.true_position(sa * 2 ** (1 / 12), sa) is None     # a semitone off: no candidate is right


def test_the_fitted_picker_scores_like_the_classifier_it_came_from():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(400, sp.N_FEATURES))
    y = X[:, 0] + 0.3 * rng.normal(size=400) > 0
    picker, clf = T.fit(X, y, version="test")
    assert np.allclose(picker.scores(X), clf.decision_function(X))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
