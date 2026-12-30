"""Make a clean recording sound like a phone in a room, from measured responses.

A random chain per copy: a loudspeaker colouring (low cut, high shelf), a real room impulse response (BUT ReverbDB),
a measured phone impulse response (POLIPHONE), a real background noise (MUSAN) at 0 to 20 dB SNR, and a round trip
through Opus or AAC (what Chrome and Safari record). Some rooms, phones and noises are held out for testing only.
The Sa picker trained on these copies was not adopted (benchmark/leaderboard.md, 2026-12-30), so
the live one does not use them.

The response sets are CC BY 4.0 and live in data/augment/ (gitignored); load them with Assets.from_disk().
"""
from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from raaga_id.config import ROOT

SR = 44100
AUGMENT = ROOT / "data" / "augment"
TEST_ROOMS = frozenset({"C236", "R112", "D105"})
TEST_PHONES = frozenset({"iphone_13", "xiaomi_12", "moto_g9_power", "poco_x4_pro", "realme_gt"})
NOISE_TEST_EVERY = 5               # every fifth noise file, by sorted name, is test-only
SNR_DB = (0.0, 20.0)
MAX_NOISE_SECONDS = 30.0
LOW_CUT_HZ = (80.0, 250.0)
HIGH_SHELF_DB = (-6.0, 3.0)
CODEC_KBPS = (32, 48, 64)


# BUT ReverbDB's folder names -> the short room names its page (and the held-out list) uses.
BUT_ROOMS = {"VUT_FIT_Q301": "Q301", "VUT_FIT_L207": "L207", "VUT_FIT_L212": "L212", "VUT_FIT_L227": "L227",
             "VUT_FIT_E112": "E112", "VUT_FIT_D105": "D105", "VUT_FIT_C236": "C236",
             "Hotel_SkalskyDvur_Room112": "R112", "Hotel_SkalskyDvur_ConferenceRoom2": "CR2"}


def _read(x, seconds: float | None = None):
    """An array as it is, or a sound file read now: mono, at SR, at most `seconds` of it."""
    if not isinstance(x, Path):
        return x
    import librosa

    return librosa.load(str(x), sr=SR, mono=True, duration=seconds)[0]


@dataclass
class Assets:
    """Responses and noises, each an array at SR or a file path that is read only when a copy uses it."""

    rooms: dict                    # room name -> list of impulse responses
    phones: dict                   # phone name -> impulse response
    noises: list = field(default_factory=list)   # [(name, noise)], sorted by name

    @classmethod
    def from_disk(cls, root: Path = AUGMENT):
        phones = {p.stem.removeprefix("IR_"): np.load(p, allow_pickle=False).astype(float)
                  for p in sorted((root / "poliphone").rglob("IR_*.npy"))}
        rooms: dict = {}
        for wav in sorted((root / "but_reverb").rglob("RIR/*.wav")):
            folder = next((part for part in wav.parts if part in BUT_ROOMS), None)
            if folder is None:
                raise ValueError(f"unknown BUT ReverbDB room: {wav}")
            rooms.setdefault(BUT_ROOMS[folder], []).append(wav)
        noises = sorted((wav.stem, wav) for wav in (root / "musan").rglob("*.wav") if "noise" in wav.parts)
        if not (phones and rooms and noises):
            raise FileNotFoundError(f"augment data missing under {root} (phones {len(phones)}, rooms {len(rooms)}, "
                                    f"noises {len(noises)}): python -m tools.fetch_data get musan but_reverb; "
                                    "POLIPHONE's IRs_devices folder comes from zenodo.org/records/13903412")
        return cls(rooms=rooms, phones=phones, noises=noises)


def choose(assets: Assets, split: str, rng) -> dict:
    """Which room, response, phone and noise a copy uses, drawn only from the split's own share."""
    test = split == "test"
    rooms = sorted(r for r in assets.rooms if (r in TEST_ROOMS) == test)
    phones = sorted(p for p in assets.phones if (p in TEST_PHONES) == test)
    noises = [n for i, (n, _) in enumerate(assets.noises) if (i % NOISE_TEST_EVERY == 0) == test]
    room = rooms[int(rng.integers(len(rooms)))]
    return {"room": room, "rir": int(rng.integers(len(assets.rooms[room]))),
            "phone": phones[int(rng.integers(len(phones)))], "noise": noises[int(rng.integers(len(noises)))],
            "snr_db": float(rng.uniform(*SNR_DB)), "low_cut_hz": float(rng.uniform(*LOW_CUT_HZ)),
            "shelf_db": float(rng.uniform(*HIGH_SHELF_DB)), "codec": ("opus", "aac")[int(rng.integers(2))],
            "kbps": int(CODEC_KBPS[int(rng.integers(len(CODEC_KBPS)))])}


def convolve(y, ir):
    """y through an impulse response, same length and loudness."""
    from scipy.signal import fftconvolve

    y = np.asarray(y, dtype=np.float64)
    out = fftconvolve(y, np.asarray(ir, dtype=np.float64))[: y.size]
    return out * np.sqrt(np.mean(y ** 2) / (np.mean(out ** 2) + 1e-20))


def speaker(y, low_cut_hz: float, shelf_db: float):
    from scipy.signal import butter, sosfilt

    y = sosfilt(butter(2, low_cut_hz, btype="high", fs=SR, output="sos"), np.asarray(y, dtype=np.float64))
    high = sosfilt(butter(2, 4000, btype="high", fs=SR, output="sos"), y)
    return y + (10 ** (shelf_db / 20) - 1) * high


def add_noise(y, noise, snr_db: float, rng):
    """y plus a stretch of noise (looped if short, from a random start) at snr_db."""
    y = np.asarray(y, dtype=np.float64)
    noise = np.asarray(noise, dtype=np.float64)
    start = int(rng.integers(noise.size))
    n = np.resize(np.roll(noise, -start), y.size)
    n *= np.sqrt(np.mean(y ** 2) / (np.mean(n ** 2) + 1e-20) / 10 ** (snr_db / 10))
    return y + n


def codec(y, kind: str, kbps: int):
    """A round trip through Opus (WebM) or AAC (M4A), as browsers record, back to mono SR."""
    import soundfile as sf

    ext, enc = {"opus": (".webm", ["-c:a", "libopus"]), "aac": (".m4a", ["-c:a", "aac"])}[kind]
    with tempfile.TemporaryDirectory() as t:
        src, mid, dst = Path(t) / "a.wav", Path(t) / f"b{ext}", Path(t) / "c.wav"
        sf.write(str(src), np.asarray(y, dtype=np.float32), SR)
        run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)  # noqa: E731
        run("-i", str(src), *enc, "-b:a", f"{kbps}k", "-ac", "1", str(mid))
        run("-i", str(mid), "-ac", "1", "-ar", str(SR), str(dst))
        out, _ = sf.read(str(dst), dtype="float32")
    return out


def simulate(y, assets: Assets, split: str, seed: int, with_codec: bool = True):
    """(the copy as a phone in a room would hear it, the chain's choices). Repeatable per seed."""
    rng = np.random.default_rng(seed)
    c = choose(assets, split, rng)
    out = speaker(y, c["low_cut_hz"], c["shelf_db"])
    out = convolve(out, _read(assets.rooms[c["room"]][c["rir"]]))
    out = convolve(out, assets.phones[c["phone"]])
    noise = _read(dict(assets.noises)[c["noise"]], seconds=MAX_NOISE_SECONDS)
    out = add_noise(out, noise, c["snr_db"], rng)
    out = out / (np.abs(out).max() + 1e-9) * 0.9
    if with_codec:
        out = codec(out, c["codec"], c["kbps"])
        out = np.pad(out, (0, max(0, len(y) - out.size)))[: len(y)]
        out = out / (np.abs(out).max() + 1e-9) * 0.9
    else:
        c = {k: v for k, v in c.items() if k not in ("codec", "kbps")}
    return out.astype(np.float32), c
