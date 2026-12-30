# Leaderboard: frozen benchmark

Test set: `benchmark/test_track_ids.json`, 129 held-out Saraga Carnatic tracks across
40 raagas, track-level split (no window leakage). 40-way raaga ID, track-level
top-k with window probabilities averaged. **Chance: top1 = 0.025, top3 = 0.075.**

| date | features | model | top1 | top3 | notes |
|------|----------|-------|------|------|-------|
| 2026-07-03 | chroma + MFCC + spectral (raw, no tonic) | XGBoost | 0.083 | 0.250 | **at chance**: train top1=1.0 (overfit); model memorized recording timbre, not raaga |
| 2026-07-03 | tonic-relative pitch-class histogram, **drone-argmax** tonic | XGBoost | 0.167 | 0.583 | Sa estimated from the drone, chroma shifted to Sa; timbre features dropped. Above chance. |
| 2026-07-03 | tonic-relative chroma, **precise Saraga ctonic** | XGBoost | 0.417 | 0.583 | per-track ground-truth tonic; drone-argmax was wrong on 7/12 clips. |
| 2026-07-03 | tonic-normalized PCD, 120-bin, from pitch tracks | XGBoost | 0.500 | 0.833 | predominant-melody pitch (not audio chroma), the actual raaga fingerprint. |
| 2026-07-03 | **PCD + IAMRRD pooled** (Saraga 45 + IAMRRD 131 train tracks) | XGBoost | **0.667** | **0.917** | cross-dataset: train includes IAMRRD, test = held-out Saraga. More data on top of the feature win. |

**Cross-validated (the reliable estimate).** 4-fold track-level CV, every track held out
once (`tools/cross_validate`, retired 2026-11-10 with the other one-off experiment scripts behind
this page's older entries: `tdms_experiment`, `tdms_benchmark`, `cnn_spike`; all are in git history
at commit 2f52340):

| feature / data | tracks | CV top1 | CV top3 |
|---|---|---|---|
| chroma, drone-argmax tonic | 57 | 0.281 (3.4×) | 0.509 (2.0×) |
| chroma, precise Saraga ctonic | 57 | 0.316 (3.8×) | 0.544 (2.2×) |
| pitch-track PCD, 120-bin (Saraga) | 57 | 0.684 (8.2×) | 0.877 (3.5×) |
| **pitch PCD + IAMRRD (pooled)** | 188 | **0.840 (10×)** | **0.947 (3.8×)** |

Two levers, both real: **(1) feature**: a 120-bin tonic-normalized histogram of the
**predominant-melody pitch** more than doubled CV top1 (0.316 → 0.684) vs audio-chroma,
which was noisy (harmonics/percussion/12-TET). **(2) data**: pooling IAMRRD's 131
Carnatic tracks (11 of our 12 raagas overlap; only Saurāṣtraṁ is Saraga-only) lifted the
held-out-Saraga holdout 0.500 → 0.667 and pooled CV to 0.840/0.947. (The pooled CV's 188
denominator differs from the Saraga-only 57, so the honest cross-data comparison is the
0.500 → 0.667 holdout on the fixed benchmark.)

**Caveats / open items.** Traditions filtered to Carnatic (Hindustani shares raaga names
but they're different ragas). PCD needs a pitch track + tonic: annotated corpora give
both, so training/eval are clean, but **inference on a raw user clip needs on-device
predominant-pitch extraction + tonic** (not yet wired; the demo still runs the old chroma
model). That's the next gap to close.

**Next levers (expected to move these):**
- More data: CMD / IAMRRD to grow per-raaga track counts, now the top limiter.
- Richer features: TDMS, then CNN on tonic-normalized mel/CQT; gamaka-aware feats.
- Robust inference-time tonic (tune essentia params, or a better heuristic).

---

## 40-raaga model (scaled up, 2026-07-03)

Expanded the vocabulary to the **full 40-raaga Carnatic set** (every raaga in IAMRRD,
~12 tracks each; Saraga pools in). Same PCD pipeline, retrained on 567 pooled tracks; new
frozen benchmark = 129 held-out tracks across 40 raagas.

| eval | top1 | top3 |
|------|------|------|
| holdout (129 tracks) | 0.682 | 0.899 |
| **4-fold CV (567 tracks)** | **0.780** | **0.926** |

Chance at 40-way = top1 0.025 / top3 0.075 → the model is **31× / 12× chance**. Going
12→40 raagas cost only ~6 pts top1 / ~2 pts top3; IAMRRD's extra data carried it.

**Inference is now wired (fully automatic):** essentia Melodia pitch + compiam
TonicIndianMultiPitch tonic (numpy<2 inference env, see `environment-inference.yml`) →
PCD → model; the demo (`apps/identify`) runs this. **Needs a drone**: drone-less test
(isolated vocal) collapses tonic 0.67→0.33 and top1 0.73→0.33, so a-cappella is
unreliable, but concert/TV audio (has a tanpura) is fine.

### Calibration (2026-07-03)

Window-averaging left the softmax **under-confident**, so displayed %s read as falsely flat.
Temperature scaling (one scalar, fit on 4-fold OOF predictions; `tools/calibrate.py`, since retired):

| metric | before | after |
|--------|--------|-------|
| ECE (↓ better) | 0.374 | **0.057** |
| NLL (↓ better) | 1.291 | 0.892 |
| mean top-1 confidence | 0.406 | 0.724 |
| top-1 accuracy | 0.780 | 0.780 (argmax-preserving) |

**T = 0.448** (< 1 ⇒ sharpen). Stored in `models/raaga_xgb.calib.json`, applied in
`RaagaXGB._decode`. Accuracy is untouched; only the confidence numbers become honest
(a "70%" is now right ~70% of the time). Allied raagas (Mōhanaṁ/Bilahari/Bēgaḍa) stay
relatively close because PCD is blind to gamaka; that's the next lever (TDMS).

### Gamaka feature: TDMS vs PCD (2026-07-03)

Track-level 4-fold CV (567 tracks, 40 raagas; `tools/tdms_experiment.py`): does the
Time-Delayed Melody Surface (Gulati et al., ISMIR 2016; `features.tdms`, 48×48, delay 0.3 s)
capture the gamaka/movement the static PCD discards?

| feature | top1 | top3 | allied triple (Mōhanaṁ/Bilahari/Bēgaḍa, n=42) |
|---------|------|------|-----------------------------------------------|
| PCD (120d) | 0.658 | 0.840 | 0.548 |
| **TDMS (2304d)** | **0.725** | **0.869** | **0.714** |
| PCD+TDMS (2424d) | 0.709 | 0.852 | 0.667 |

**TDMS wins outright (+6.7 pts top1) and lifts the allied triple +17 pts**: gamaka is the
missing signal. PCD+TDMS is *worse* than TDMS alone (the surface's diagonal already carries the
pitch marginal, so PCD is redundant). NB these are *track-level*; production PCD is windowed +
aggregated (0.780), so the next step is a windowed-TDMS run on the frozen set before swapping the
inference feature. Then TDMS→CNN.

### Windowed TDMS is now the production feature (2026-07-03)

Windowing lifted TDMS the same way it lifted PCD. Aggregated 4-fold CV (matches production,
`tools/tdms_benchmark.py`) and the frozen 129-track benchmark:

| feature (aggregated) | CV top1 | CV top3 | CV allied | frozen top1 | frozen top3 |
|----------------------|---------|---------|-----------|-------------|-------------|
| windowed PCD (was live) | 0.780 | 0.926 | 0.714 | 0.682 | 0.899 |
| **windowed TDMS (now live)** | **0.866** | **0.954** | **0.881** | **0.798** | **0.938** |

**+8.6 pts CV top1, +11.6 pts frozen top1, allied triple +16.7 pts.** Feature = 30 s windows,
delay 0.3 s, 48×48 surface (`features.model_windows`, the single feature used by train /
evaluate / calibrate / inference, so it can't drift). Model shrank 57 MB → 20 MB. Next rung:
TDMS → 2-D CNN (the surface is an image).

Calibration refit on the TDMS model: **T = 0.475, ECE 0.356 → 0.062, NLL 0.978 → 0.647,
mean top-1 confidence 0.510 → 0.810** (accuracy unchanged, argmax-preserving). Same story as
PCD; window-averaging left it under-confident.

### CNN on the TDMS surface beats the XGBoost floor (spike, 2026-07-03)

The 48×48 TDMS surface is an image, so a small 2-D CNN can learn spatial gamaka structure the
flat-vector XGBoost can't (`tools/cnn_spike.py`; same frozen split, same per-track mean-softmax
aggregation). **Key architecture note:** global-average-pool *fails* (top1 0.333): it discards
*where* the off-diagonal mass sits, which IS the raga signal; a position-preserving **flatten
head** is essential.

| model | frozen top1 | frozen top3 |
|-------|-------------|-------------|
| XGBoost on TDMS (live) | 0.798 | 0.938 |
| **CNN on TDMS** (4 seeds) | **0.868** (0.853–0.884) | **0.959** (0.953–0.961) |

**+7.0 pts top1**, robust across seeds (worst seed still +5.5). NOT yet productionized: adds a
**torch dependency to the Space** (heavier image / slower cold-start), needs `RaagaCNN` promoted +
a val-split checkpoint + seed-averaging + calibration refit. Decision gated behind the real-world
benchmark: if real-world is limited by tonic/domain not model capacity, the torch weight isn't
worth it yet.

### Junk gate: drop non-melodic windows (2026-07-04)

Added a **voiced-fraction gate** (`config.MIN_VOICED_FRAC = 0.5`): a window whose predominant
melody is voiced <50% of the time (percussion solos, speech/applause, long silences, no stable
melody for Melodia to track) is dropped, in both training and inference. Flags ~4.2% of corpus
windows as junk. Retrained + refit calibration:

| model | frozen top1 | frozen top3 |
|-------|-------------|-------------|
| windowed TDMS (was live) | 0.798 | 0.938 |
| **+ junk gate (now live)** | **0.806** | **0.946** |

Small lift on *studio* audio (already clean); the larger payoff is on real-world clips, which
carry far more junk, to be confirmed on the real-world benchmark. Gate is a config knob, tunable.

### Surface augmentation: train on clean + degraded TDMS (2026-09-13)

The studio to in-the-wild gap is an ACOUSTIC problem, not a data-coverage one: reverb, noise, and
a weak/absent drone corrupt the melody surface. Pooling more *clean* data (Saraga, contributor
clips) sharpens studio but *hurts* wild (measured: +0.027 studio / -0.075 wild). Instead,
regularise against that corruption directly, train on the clean train split PLUS one
surface-degraded copy of every window (`tools/train_dual.degrade`, then named `hindustani_spike`: gaussian blur + spurious
mass + a +-1-bin tonic jitter). The model learns raaga structure that survives the wild, and it
improves BOTH benchmarks at once:

| model | frozen top1 | held-out 25% CV | in-the-wild top1 | in-the-wild top3 |
|-------|-------------|-----------------|------------------|------------------|
| clean (incumbent) | 0.806 | 0.877 | 0.362 | 0.512 |
| **+ surface augmentation** | **0.830** | **0.908** | **~0.40-0.45** | **~0.61-0.63** |

Carnatic CV +0.05, Hindustani flat (no cross-tradition damage), and it beats the incumbent with
*fewer* rounds (300 vs 400). The gain is stable across degradation seeds; the in-the-wild range
reflects seed variation on the 80-clip set. Rebuild with `python -m tools.train_dual fitfull`
(augment defaults on). Corrects an earlier note that "augmentation regressed", that was pitch/tempo
augmentation; *surface* degradation is a different, and clearly positive, lever. Ships on the next
recognizer redeploy.

### Tonic estimator swap: compiam -> essentia (2026-09-14)

Tonic accuracy had never been measured against ground truth, only ever by comparing two estimators
to each other. Saraga ships a per-track `.ctonic.txt`, so `tools/tonic_bench` now scores Sa directly,
on clean audio and on audio degraded toward real-world conditions (drone suppression, pink noise,
reverb, phone band-limit).

**Tonic accuracy** (within 50 cents, identical audio, 150 s, n=39):

| estimator | clean | degraded |
|---|---|---|
| compiam `TonicIndianMultiPitch` (was) | 0.87 | 0.46 |
| **essentia `TonicIndianArtMusic` (now)** | **0.90** | **0.59** |

**And it converts.** Controlled A/B on the real-world benchmark, same tool, same 80 clips, same dual
model, only the estimator differing:

| tonic estimator | in-the-wild top1 | in-the-wild top3 |
|---|---|---|
| compiam (was) | 0.475 | 0.725 |
| **essentia (now)** | **0.537** | **0.762** |

**+6.2 pts top1, +3.7 pts top3** from the tonic alone. A wrong Sa mis-normalizes the TDMS and yields
a *confident wrong* raaga, so tonic gates everything downstream; this is the cheapest lever we have
found (no retraining, no new data).

`minTonicFrequency` deliberately stays at 100 Hz. A 130 Hz floor scores better on the degraded set
(0.64), but Saraga's annotated tonics span only 131-197 Hz while real ones go lower, and the
real-world clips include correct predictions at Sa ~103, 105, 110 and 117 Hz. That floor would have
made exactly those unfindable: a benchmark-optimal choice that is production-wrong.

**Two measurement bugs fixed alongside, both of which had been hiding real numbers:**
- `tools/realworld_eval` matched clip labels against model classes by folding the class name
  directly. The dual model tags classes with a tradition (`Kalyāṇi (Carnatic)`) while clip lists hold
  the bare name, so NOTHING matched and all 80 clips were skipped. This benchmark had been scoring
  zero clips against the shipped model; earlier wild figures came from an ad-hoc script instead.
- Essentia algorithm objects are stateful (a reused instance raises "No peak locations" on its
  second compute). compiam hid this by re-instantiating internally, so the estimator now builds a
  fresh algorithm per call, with a test pinning it.

**Caveat on the wild set:** all 80 clips extract cleanly (80/80), whereas ~46% of live sessions
return no prediction at all. This benchmark is systematically easier than production, so treat wild
numbers as directional. Production `reason` telemetry (`too_short` / `tonic_failed` / `no_windows`)
now records the live failure mix.

### Swara chains: the order of notes, fused with the model (2026-10-24)

TDMS records how pitch moves over one 0.3 s step. A raaga's grammar runs longer: zig-zag (vakra)
movement, notes that appear only inside certain phrases, characteristic sañcāras. Each raaga now
gets a second-order Markov chain over swaras (`raaga_id/swara.py`): the melody becomes phrases of
semitones above Sa (holds under 60 ms are gamaka transit and dropped, repeats merge, a pause over
250 ms ends a phrase), and a clip is scored by how likely each raaga's chain finds its phrases. The
shipped model is unchanged; its clip probabilities are fused with the chain scores
(`log p + 20 × score`, then a fresh temperature), tuned by `tools/train_swara` on held-out tracks.

**Real-world benchmark** (80 clips, production front end):

| model | top-1 | top-3 |
|---|---|---|
| shipped (TDMS + surface augmentation) | 0.537 | 0.762 |
| **+ swara chains** | **0.688** | **0.787** |

16 clips fixed, 4 broken (exact McNemar p ≈ 0.01). By instrument, top-1: vocal 0.750, flute 0.800,
violin 0.700, veena 0.600, nadaswaram 0.400.

**Held-out studio tracks** (the 195 tracks the shipped model never trained on), top-1:

| clip length | shipped | + swara chains |
|---|---|---|
| one 30 s window | 0.554 | **0.600** |
| first 150 s (what the app analyses) | 0.800 | **0.851** |
| whole track | 0.908 | 0.913 |

The gain is largest on the short clips the app actually gets; on whole studio tracks the surface
alone was already near its ceiling.

**At the site's confidence thresholds** (real-world clips, 150 s): answers named at ≥ 0.45 were
right 56% of the time before and **81%** now; the median confidence of a wrong answer fell from 0.62
to 0.44, so the existing "not sure" threshold now catches most wrong answers.

The proposal behind this predicted the chains might *fail* on phone audio, because turning pitch
into swaras is fragile there. They held up better than the TDMS surface did: the chain alone scored
0.688 on the real-world set.

**Measurement trap found on the way:** `GroupKFold`'s "first 75/25 split" is not the same split
across scikit-learn versions (1.5.2 and 1.9.0 share only 1,030 of 3,229 held-out windows). Scored
on the other version's split, the shipped model looked like it had trained on its held-out set
(0.875 window top-1 against a true 0.613). `tools/train_swara` now refuses to tune unless the
shipped model scores like a model that has never seen the held-out tracks.

### Tonic on every annotated Saraga recording (2026-11-09)

The September tonic figures came from 39 recordings, and the `tools/tonic_bench` they cite was
never committed. It is now (`tools/tonic_bench.py`), run over **all 197** Saraga Carnatic
recordings that ship both a mix and an annotated `.ctonic.txt`. Two data quirks had hidden most of
them: 116 mixes are named `x.mp3.mp3`, and every annotation has a binary macOS `._` twin.

**essentia `TonicIndianArtMusic`, clean audio, first 150 s, n=197:**

| outcome | recordings | share |
|---|---|---|
| Sa within 50 cents | 157 | 0.797 |
| Sa an octave away (harmless: features fold octaves) | 2 | 0.010 |
| **Pa taken for Sa** | 20 | 0.102 |
| **Ma taken for Sa** | 13 | 0.066 |
| other | 5 | 0.025 |

Usable Sa **0.807**, down from 0.90 on the 39-recording sample. The misses are not scattered:
33 of 38 are a fifth or a fourth, the drone's Pa (or Ma) read as its Sa. That is a single,
targetable confusion, and on clean concert audio it already sends about one recording in six into
the wrong key before any model runs.

The Indian Art Music Tonic Dataset (Zenodo 1257113, 597 annotated recordings) could not be used:
it distributes features only, its recordings do not overlap the local Saraga audio, and the audio
of the overlapping raaga-recognition recordings is restricted.

### The tonic needs listening time, not tuning (2026-11-09)

`TonicIndianArtMusic`'s own settings were swept on half the `tools/tonic_bench` concerts (number of
harmonics, harmonic weight, salience peaks, magnitude threshold); none beat the defaults, and
several lost up to 0.10. The 100-375 Hz search range stays fixed on purpose (see 2026-09-14). The one
thing that mattered is how much audio the estimator hears. All 197 recordings, clean audio:

| audio heard | usable Sa | Pa/Ma taken for Sa |
|---|---|---|
| 15 s | 0.584 | 0.249 |
| 30 s | 0.680 | 0.228 |
| 45 s | 0.761 | 0.173 |
| 60 s | 0.777 | 0.162 |
| 90 s | 0.797 | 0.157 |
| 150 s (the old cap) | 0.807 | 0.168 |
| **300 s (the tonic's new cap)** | **0.858** | 0.137 |

On the held-out half of the concerts (64 recordings, never used to choose), 300 s took usable Sa
0.766 -> 0.812 (7 fixed, 4 broken). On the real-world benchmark, with the melody analysis unchanged
at 150 s:

| tonic from | top-1 | top-3 |
|---|---|---|
| first 150 s | 0.688 | 0.787 |
| **first 300 s** | **0.713** | **0.800** |

(4 clips fixed, 2 broken.) Each test alone is small; they agree. Only uploads benefit: in the last 30
days 98 of 142 uploads ran past 150 s, while live listens averaged **33.5 s**, where Sa is right only
about two times in three even on clean audio. Keeping live listeners going from 30 to 45 s is worth
more to the tonic (+8 points) than any setting.

### The first minute: notes heard, and a count that was dropped (2026-11-10)

The live screen shows no raaga names for the first minute (2026-11-09). To keep visitors listening it
now shows the evidence building up: Sa, then each swara as it is heard. Both thresholds were measured
on the 80 real-world clips through the production path, at 15 to 60 s of audio.

**Notes heard.** A swara lights when its strongest sthana holds at least 5% of the melody in two
replies in a row. Median swaras lit (of 7): 2% lights 6-7 (gamaka smears light almost everything), 5%
lights 4-5 (close to a raaga's own five to seven), 8% lights 4.

**"Raagas still in the running" (designed, not shipped).** Counting raagas at or above a calibrated
probability does not hold up: at 1%, the true raaga is inside the count only 54% / 66% / 77% of the
time at 15 / 30 / 60 s, and the count sits at 4-5 from 15 s on instead of shrinking. The model is
confident early even when wrong, so the number would be a guess presented as evidence. A count of
raagas whose scale fits the notes heard was also ruled out: the data-derived swara profiles
(raaga_profiles.json) are too smeared by gamaka to define a raaga's notes.

### Searching for Sa only near the singer's range (2026-11-10, not adopted)

The literature suggests restricting the Sa search to one octave set by the singer's register
(Gulati et al., JNMR 2014). Pre-registered on the `tools/tonic_bench` concerts, split by concert: Sa
searched only in an octave below the median sung pitch, its one setting chosen on the tune half. On
the confirm half (64 recordings) usable Sa fell from 0.719 to **0.438** at 60 s (4 fixed, 22 broken)
and from 0.766 to 0.500 at 150 s. The median sung pitch has no fixed distance from Sa, and any octave
window still holds Ma and Pa, so the rule mostly cut the true Sa out. This is the third Sa heuristic
to fail after the fact (see 2026-09-14 and 2026-11-09); listening time is what helps.

### Training on what the site computes (2026-11-12, not adopted)

The model trains on the dataset's own pitch files and its hand-annotated Sa; the site computes pitch
with Essentia's Melodia and estimates Sa. With the dataset's audio (Zenodo 7278511, used locally, never
redistributed) the live recipe was retrained on the site's own features: same 776 of 777 tracks, the
shipped model's held-out split, augmentation and swara chains. Pre-registered pass mark: real-world
top-1 at least 59/80 and top-3 at least 0.800. The control first: the live model re-scored 0.713 /
0.800.

| model | real-world top-1 | top-3 |
|---|---|---|
| live (dataset pitch, annotated Sa) | **0.713** | 0.800 |
| site features (Melodia pitch, estimated Sa) | 0.662 | 0.812 |

It failed. The site's Sa is usable on about 90% of these studio recordings (429/477 Carnatic,
271/299 Hindustani); training on the other 10% taught the model noise rather than robustness. The
mismatch between training and use is not what limits accuracy.

### Contributed clips as a second real-world test (2026-11-12)

The ten contributions in raagas the model knows (performers' own labels, unverified) score **1/10**
top-1 and 2/10 top-3 with the live model. Six are under 40 s and four under 20 s; the one right
answer is the one long clip (4 min 51 s). Three Carnatic clips were answered with Hindustani raagas.
The contribute page now asks for a minute or more (2026-11-12). Every trial is scored on these too,
reported beside the 80 clips; ten clips are too few to gate on.

### Contributions in training (2026-12-12, not adopted)

Seven contributions of a minute or more (50 windows, about 15 minutes; Kanada and Ragesri, at exactly
60 s, gave no usable window) were added to the live recipe: clean, once, never degraded, never in the
held-out set, and to the swara chains too (`python -m tools.train_dual commons`). The pass mark was
set before training: no worse than live on the 80 real-world clips.

| model | held-out top-1 | real-world top-1 | real-world top-3 |
|---|---|---|---|
| live (re-scored as the control) | 0.908 | 0.713 (57/80) | 0.800 |
| + contributions | 0.908 | 0.688 (55/80) | 0.800 |

Not adopted: two fewer right answers, within noise but below the mark. Fifty windows are under half a
percent of the training set, so no lift was expected yet; the step stays in the recipe so the next
retrain takes every contribution pulled by then. The ten contributions used as a second test set
(above) are training data from now on; keep later contributions back to test on.

### Learned Sa picker (2026-12-28, adopted)

When Essentia's Sa is wrong it has almost always taken Pa, Ma or Ga for Sa, so the right Sa is one of four
candidates: its answer T, or T+5, T+7, T+8 semitones. A logistic regression (`raaga_id/sa_pick.py`,
`tools/train_sa_pick`) picks among them from the drone (Essentia's pitch salience peaks over every frame, read at
each semitone around a candidate) and the melody folded on each. Trained on clean and phone-like copies (room echo,
pink noise at 10 dB, a 200 to 6000 Hz band) of the IAMRRD training tracks only. The pass marks were written before
the trial; the live model is unchanged.

**Pick accuracy** (grouped cross-validation on the training tracks, cases where the right Sa is a candidate):

| audio | Essentia alone | with the picker |
|---|---|---|
| phone-like, 30 s | 0.748 | 0.871 |
| phone-like, 60 s | 0.775 | 0.910 |
| phone-like, 150 s | 0.834 | 0.933 |
| clean, 150 s | 0.885 | 0.954 |

With whole singers held out instead of tracks, phone-like 60 s is 0.896, so it is not remembering voices.

**Top-1 through the production pipeline** (`audio_to_features` + the live model), the 196 held-out tracks:

| audio | without | with | fixed / broken |
|---|---|---|---|
| phone-like, 30 s | 72 | 83 | 12 / 1 |
| phone-like, 60 s | 104 | 114 | 16 / 6 |
| phone-like, 150 s | 131 | 152 | 23 / 2 |
| clean, 30 s | 90 | 100 | 12 / 2 |
| clean, 60 s | 126 | 135 | 13 / 4 |
| clean, 150 s | 155 | 167 | 14 / 2 |
| real-world 80 clips | 0.713 / 0.800 | 0.713 / 0.800 (top-1 / top-3) | no change |

Report-only sets: the 31 contributions, top-1 6 to 7 and top-3 10 to 12; an iPhone recording of the replay test,
8 to 12 of 30. The real-world clips do not move: their drones are clear, which is where Essentia is already right.
The drone is read from at most the first 150 s (the longest span it was trained on); on a Mac that costs 0.2 s
for 60 s of audio and 0.4 s for 150 s, and more on the 0.5 vCPU container. If the step fails, Essentia's Sa stands. An earlier scorer that read the melody alone could not beat
Essentia (0.756 against 0.811, 2026-12-16): the drone is the cue that carries it.

### Sa picker trained on measured phones and rooms (2026-12-30, not adopted)

One change to the picker above: two more copies of each training track, made to sound like a real phone in a real
room (`tools/phone_sim`). Each copy goes through a loudspeaker colouring, a measured room response (BUT ReverbDB),
a measured phone response (POLIPHONE), a real background noise (MUSAN) at 0 to 20 dB, and an Opus or AAC round
trip. Three rooms, five phones and a fifth of the noises were kept for testing only. The six pass marks were
written before the trial, and all six were needed.

| pass mark | live picker | new picker | result |
|---|---|---|---|
| Sa right, held-out phones and rooms, 60 s (197 Saraga concerts), at least +0.03 | 124 (0.629) | 133 (0.675) | pass |
| raaga top-1, held-out phones and rooms, 60 s (196 tracks), no worse | 64 | 66 | pass |
| raaga top-1, the older phone-like copy, 60 s (196 tracks), at most 2 fewer | 114 | 116 | pass |
| Sa right, clean, 150 s (197 Saraga concerts), at most 0.01 lower | 169 (0.858) | 167 (0.848) | **fail** |
| raaga top-1, real-world 80 clips, at most 1 fewer | 57 | 56 | pass |
| raaga top-1, iPhone replay (30 and 10 excerpts), at most 1 fewer on each | 12 and 6 | 12 and 6 | pass |

Not adopted. The miss on clean audio is a fraction of one concert, but clean 60 s went the same way (165 to 161),
and on 151 real recordings (the clips, the iPhone replay and 31 contributions) it fixed no first answer and broke
one. The gain shows only on simulated phones. More simulation is unlikely to help the picker; real phone
recordings with a known raaga are what is missing.
