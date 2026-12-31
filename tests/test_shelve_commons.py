"""Unit tests for pipeline.shelve_commons: which use each pending contribution is marked for. No D1."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline import shelve_commons as S

DUAL = {"Tōḍi (Carnatic)", "Bhairav (Hindustani)"}


def _row(**kw):
    return dict(id=1, raaga="Tōḍi", tradition="carnatic", r2_key="contrib/a.webm", audio_sha256="a" * 64, is_own=1,
                verification_status="unverified", label_source="contributor_declared", split="pending") | kw


@pytest.mark.parametrize("row, use", [
    ({}, "test"),                                              # a raaga the model knows: measure on it
    ({"raaga": "Lathangi"}, "held"),                           # not yet a class: keep for when it is
    ({"split": None}, "test"),
    ({"split": ""}, "test"),
    ({"verification_status": "disputed"}, None),               # still needs a person
    ({"is_own": 0}, None),
    ({"raaga": ""}, None),
    ({"split": "rejected"}, None),                             # already decided, never overwritten
    ({"split": "train"}, None),
    ({"split": "held", "raaga": "Lathangi"}, None),            # already held, and still not a class
])
def test_use_for(row, use):
    assert S.use_for(_row(**row), DUAL) == use


def test_a_held_clip_moves_to_test_once_its_raaga_is_a_class():
    assert S.use_for(_row(raaga="Lathangi", split="held"), DUAL | {"Latāngi (Carnatic)", "Lathangi (Carnatic)"}) == "test"


def test_sql_marks_only_rows_that_have_not_changed_since_they_were_read():
    sql = S.update_sql({"test": [7, 9], "held": [3]})
    assert sql == ("UPDATE contributions SET split = 'test' WHERE id IN (7, 9) AND COALESCE(NULLIF(split, ''), 'pending') IN ('pending', 'held'); "
                   "UPDATE contributions SET split = 'held' WHERE id IN (3) AND COALESCE(NULLIF(split, ''), 'pending') IN ('pending', 'held');")


def test_nothing_to_mark_is_no_sql():
    assert S.update_sql({"test": [], "held": []}) == ""
