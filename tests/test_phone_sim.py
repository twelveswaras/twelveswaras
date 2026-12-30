"""The measured phone-and-room simulation (tools/phone_sim), used for the Sa picker trial of 2026-12-30.

    python tests/test_phone_sim.py

Built from synthetic responses here, so no downloaded data is needed. The codec test needs ffmpeg and is skipped
without it.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pytest

from tools import phone_sim as ps

SR = ps.SR


def _tone(hz=220.0, seconds=3.0):
    t = np.arange(int(seconds * SR)) / SR
    return (0.5 * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def _peak_hz(y):
    spec = np.abs(np.fft.rfft(y * np.hanning(y.size)))
    return np.fft.rfftfreq(y.size, 1 / SR)[int(np.argmax(spec))]


def _assets(tmp_path):
    rng = np.random.default_rng(0)
    rooms = {name: [np.r_[1.0, 0.3 * rng.standard_normal(4000) * np.exp(-np.arange(4000) / 800)]]
             for name in ("Q301", "L207", "C236", "R112", "D105")}
    phones = {name: np.r_[1.0, 0.1 * rng.standard_normal(200)] for name in ("iphone_13", "iphone_12_mini", "xiaomi_12",
                                                                         "rog_phone_5")}
    noises = [(f"noise-{i:04d}", rng.standard_normal(SR * 4).astype(np.float32)) for i in range(10)]
    return ps.Assets(rooms=rooms, phones=phones, noises=noises)


def test_noise_lands_at_the_chosen_snr():
    y = _tone()
    noise = np.random.default_rng(1).standard_normal(SR).astype(np.float32)
    out = ps.add_noise(y, noise, 10.0, np.random.default_rng(2))
    n = out - y
    assert 10 * np.log10(np.mean(y ** 2) / np.mean(n ** 2)) == pytest.approx(10.0, abs=0.5)


def test_a_response_keeps_the_length_the_loudness_and_the_pitch():
    y = _tone()
    out = ps.convolve(y, np.r_[1.0, np.zeros(50), 0.5, np.zeros(300), 0.25])
    assert out.size == y.size
    assert np.sqrt(np.mean(out ** 2)) == pytest.approx(np.sqrt(np.mean(y ** 2)), rel=0.05)
    assert _peak_hz(out) == pytest.approx(220.0, abs=2)


def test_held_out_rooms_phones_and_noises_never_reach_training(tmp_path):
    a = _assets(tmp_path)
    seen = {"room": set(), "phone": set(), "noise": set()}
    for seed in range(200):
        c = ps.choose(a, "train", np.random.default_rng(seed))
        for k in seen:
            seen[k].add(c[k])
    assert not seen["room"] & ps.TEST_ROOMS and not seen["phone"] & ps.TEST_PHONES
    assert all(int(n.split("-")[1]) % ps.NOISE_TEST_EVERY != 0 for n in seen["noise"])
    for seed in range(50):
        c = ps.choose(a, "test", np.random.default_rng(seed))
        assert c["room"] in ps.TEST_ROOMS and c["phone"] in ps.TEST_PHONES
        assert int(c["noise"].split("-")[1]) % ps.NOISE_TEST_EVERY == 0


def test_the_chain_is_repeatable_per_seed_and_keeps_the_pitch(tmp_path):
    a = _assets(tmp_path)
    y = _tone()
    one, c1 = ps.simulate(y, a, "train", seed=7, with_codec=False)
    two, c2 = ps.simulate(y, a, "train", seed=7, with_codec=False)
    other, _ = ps.simulate(y, a, "train", seed=8, with_codec=False)
    assert np.array_equal(one, two) and c1 == c2 and not np.array_equal(one, other)
    assert one.shape == y.shape and np.isfinite(one).all() and np.abs(one).max() <= 1.0
    assert _peak_hz(one) == pytest.approx(220.0, abs=3)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
@pytest.mark.parametrize("kind", ["opus", "aac"])
def test_a_codec_round_trip_keeps_the_length_and_the_pitch(kind):
    y = _tone(seconds=4.0)
    out = ps.codec(y, kind, 48)
    assert abs(out.size - y.size) <= SR // 50            # within 20 ms
    assert _peak_hz(out[: y.size]) == pytest.approx(220.0, abs=3)


def _disk(root):
    """The folder layouts of the three downloads, in miniature."""
    import soundfile as sf

    ir = np.r_[1.0, np.zeros(1599)]
    for folder in ("VUT_FIT_L207", "VUT_FIT_C236", "Hotel_SkalskyDvur_Room112", "Hotel_SkalskyDvur_ConferenceRoom2"):
        d = root / "but_reverb" / folder / "MicID01/SpkID01_20171223_S/01"
        for kind in ("RIR", "silence"):
            (d / kind).mkdir(parents=True)
            sf.write(str(d / kind / "x.wav"), ir, 16000)
    p = root / "poliphone/POLIPHONE/IRs_devices"
    p.mkdir(parents=True)
    for name in ("iphone_13", "rog_phone_5"):
        np.save(p / f"IR_{name}.npy", np.r_[1.0, np.zeros(99)])
    n = root / "musan/musan/noise/free-sound"
    n.mkdir(parents=True)
    for i in range(6):
        sf.write(str(n / f"noise-{i:04d}.wav"), np.random.default_rng(i).standard_normal(16000) * 0.1, 16000)
    return root


def test_the_downloads_are_found_and_read_only_when_needed(tmp_path):
    a = ps.Assets.from_disk(_disk(tmp_path))
    assert set(a.rooms) == {"L207", "C236", "R112", "CR2"}          # the short names the split uses
    assert all(len(v) == 1 for v in a.rooms.values())               # responses only, not the silence recordings
    assert set(a.phones) == {"iphone_13", "rog_phone_5"} and len(a.noises) == 6
    assert all(isinstance(x, Path) for v in a.rooms.values() for x in v)
    assert all(isinstance(x, Path) for _, x in a.noises)            # not loaded: 930 files would fill the memory
    y = _tone()
    for split in ("train", "test"):
        out, _ = ps.simulate(y, a, split, seed=1, with_codec=False)
        assert out.size == y.size and np.isfinite(out).all()


def test_missing_downloads_are_reported(tmp_path):
    with pytest.raises(FileNotFoundError):
        ps.Assets.from_disk(tmp_path)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
