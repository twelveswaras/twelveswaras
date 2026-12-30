# Methodology

How twelveswaras identifies the raaga of a Carnatic clip, why each choice was made, and the
literature it builds on. Results and the full progression live in
[`benchmark/leaderboard.md`](benchmark/leaderboard.md).

## The problem

Raaga identification is audio **classification**, not fingerprinting: infer the melodic mode of
*any* performance, including unheard ones. A raaga is defined by its swaras (notes relative to
the tonic Sa) **and** its gamakas (characteristic ornamented movement between them). Both matter:
especially for *allied* raagas that share a scale but differ in phrasing.

## Pipeline

Fully automatic; the only input is audio.

1. **Predominant-melody pitch**: essentia `PredominantPitchMelodia` extracts the lead melodic
   line as an f0 contour (`raaga_id/pitch_extract.py`).
2. **Tonic (Sa)**: from the tanpura drone, via essentia `TonicIndianArtMusic` (the
   Salamon–Gulati–Serra 2012 multipitch method). compiam's `TonicIndianMultiPitch` was used
   until 2026-09; benchmarked against Saraga's ground-truth ctonic it scored 0.87 clean / 0.46 on
   degraded audio, against 0.90 / 0.59 for the essentia algorithm, worth +6.2 pts top-1 in the wild.
   On all 197 annotated Saraga Carnatic recordings (`tools/tonic_bench`, 2026-11) the essentia
   estimator finds Sa 0.80 of the time; 33 of its 38 misses land on Pa or Ma. Accuracy is set by
   how much audio it hears, not by its settings (0.68 at 30 s, 0.81 at 150 s, 0.86 at 300 s), so
   the tonic now hears up to 300 s while the melody analysis stays at 150 s. In training we use
   each corpus's tonic annotation; at inference we estimate it.
   **Learned Sa picker** (`raaga_id/sa_pick.py`, 2026-12): Essentia's last step is a fixed decision
   tree over the five tallest peaks of its pitch histogram, tuned on clean concerts, and on
   phone-like audio it chooses Pa, Ma or Ga as often as one time in four. The picker rebuilds the same
   drone histogram (Essentia's pitch salience peaks over every frame), reads it at each semitone from
   an octave below to two octaves above each of four candidates (Essentia's answer T, and T+5, T+7,
   T+8 semitones), adds the melody's pitch-class histogram folded on each, and a logistic regression
   picks one. It is trained on clean and phone-like copies of the IAMRRD training tracks
   (`tools/train_sa_pick`). Grouped cross-validation: the right Sa 0.91 of the time on phone-like
   60 s audio, against 0.77 for Essentia alone (0.90 with whole singers held out). An earlier
   scorer that used the melody alone could not beat Essentia (0.76); the drone is the cue that
   carries it. Results are in `benchmark/leaderboard.md`.
   **Tonic-normalization, hearing every note *relative to Sa*, is the central unlock.** The
   reference Harvard thesis skipped it (used absolute pitch-class chroma); adding it roughly
   doubled our accuracy.
3. **Feature: windowed Time-Delayed Melody Surface (TDMS)**, a 2-D histogram of
   `(pitch(t), pitch(t+τ))` over the tonic-normalized, octave-folded melody (τ = 0.3 s, 48×48
   bins). A steady note sits on the diagonal; **gamaka smears off-diagonal** in a
   raaga-characteristic way, so TDMS sees the *movement* the static pitch histogram discards.
   Computed over 30 s windows (`features.model_windows`, the single feature shared by train,
   evaluate, calibrate, and inference, so they can't drift).
4. **Classifier**: XGBoost (`multi:softprob`, 40 classes). Per-clip prediction averages the
   softmax over the clip's window surfaces (`RaagaXGB.aggregate_top_k`).
5. **Calibrated confidence**: a single temperature scalar (fit offline on leak-free 4-fold
   held-out tracks the model never trained on; `tools/train_swara`) reshapes the softmax so the number means what
   it says. A **confidence state** turns a tight top-2 into an honest *"close call: X vs Y"*
   instead of a false-precise single answer.

A **junk gate** (`config.MIN_VOICED_FRAC = 0.5`) drops any window whose predominant melody
is voiced less than half the time (percussion solos, speech, applause, long silences), in both
training and inference, so only windows with a trackable melody reach the feature step. It lifts
the frozen benchmark 0.798 → 0.806 / 0.938 → 0.946, and is expected to help more on real-world clips.

## Feature evolution (why TDMS)

| feature | what it captures | frozen top-1 |
|---------|------------------|--------------|
| librosa chroma + MFCC | absolute pitch class + timbre | ≈ chance (overfit / track-memorization) |
| tonic-normalized PCD (120-bin) | *which* notes, relative to Sa | strong lift |
| **windowed TDMS (48×48)** | *how* notes move (gamaka) | 0.806 / top-3 0.946 (0.798 pre-junk-gate) |
| **+ surface augmentation** | robustness to wild acoustics | **0.830** frozen; **0.537 / 0.762** in the wild |
| **+ swara chains (shipped)** | the *order* of notes: phrases, vakra movement | **0.688 / 0.787** in the wild |
| CNN on TDMS (spike, not shipped) | spatial gamaka structure | 0.868 (held behind the real-world benchmark) |

We deliberately **exclude timbre features (MFCC, spectral, ZCR)**: they encode instrument /
recording identity and invite the model to memorize tracks rather than learn raaga. The Harvard
thesis's own feature-importance analysis independently found chroma dominant and ZCR/timbre least
relevant, corroborating the pitch-focused choice.

## Evaluation

- **Frozen benchmark**: a fixed held-out set of 129 tracks across 40 raagas, split **by track**
  (no window leakage). Current: top-1 **0.830** with surface augmentation (0.806 / top-3 0.946
  before it; 0.798 / 0.938 without the junk gate; chance 0.025 / 0.075).
- **Real-world benchmark**: 80 in-the-wild clips, the number that actually matters. Current:
  top-1 **0.688**, top-3 **0.787** with swara chains; 0.537 / 0.762 without (`tools/realworld_eval`).
- **Held-out tracks**: the 25% of IAMRRD tracks the shipped model never trained on, scored per
  track and on the first 150 s (`tools/train_swara`, which checks the split really is unseen).
- **Tonic benchmark** (`tools/tonic_bench.py`): the production Sa estimator against hand-annotated
  tonics on 197 Saraga Carnatic recordings.
- **Real-world benchmark harness** (`tools/realworld_eval.py`): scores the model on
  concert/phone clips broken down **by drone presence**, to measure the studio→real-world gap the
  frozen (studio) benchmark can't.

## Known limitations

- **Drone dependency**: the tonic is found from the tanpura; drone-less solo audio collapses
  accuracy (measured ~0.67→0.33). Concert/TV audio (always has a drone) is fine.
- **Allied raagas**: janya raagas of the same parent mela share a scale and differ mainly in
  gamaka/phrasing (e.g. the Harikāmbhōji and Kharaharapriya families). TDMS narrows these
  confusions; second-order swara chains (`raaga_id/swara.py`) narrow them further (on the pairs the
  model confuses most, held-out track top-1 rose 0.647 -> 0.804 in cross-validation), but
  allied pairs remain the main source of error.
- **Domain gap**: trained on studio corpora; real-world phone/concert accuracy is being measured
  (harness above), not yet closed.

## Roadmap of methods

- **TDMS → 2-D CNN**: the surface is an image; a small CNN beat XGBoost 0.798→0.868 in a spike,
  held pending the real-world benchmark and the cost of a torch dependency.
- **Phrase / sañcāra matching**: swara chains (shipped) model phrase order statistically. Next:
  mine each raaga's most characteristic phrases from the corpus, with timestamps, for the "how to
  hear this raaga" learner panel (mined from real recordings, never generated).
- **Data augmentation** (adopted from the Harvard thesis): augment raw audio with
  **background noise** (first, to attack the domain gap), speed, and light pitch jitter, then
  re-extract pitch+tonic and retrain.

## What we do differently from the reference thesis

| | Harvard thesis (Narayanan 2024) | twelveswaras |
|---|---|---|
| tonic | none (raw absolute chroma) | tonic-normalized (relative to Sa) |
| gamaka | MFCC timbre + spectral bandwidth (indirect) | TDMS pitch-trajectory (direct) |
| model | ANN / LSTM / CNN / BERT on 50-dim vectors or mel-spectrograms | XGBoost on TDMS |
| timbre features | included (MFCC, spectral, ZCR) | excluded (avoid track-memorization) |
| augmentation | 4 kinds, 9× data | none yet, adopting |
| scope | up to 15 raagas (86%) | 70 raagas (0.830 frozen) |

The thesis's headline results (its BERT failed at 10 raagas; its simple ANN beat CNN/LSTM at
scale) support our "strong model on a good, raaga-specific feature" bet over heavier
architectures. Its future-work list (*retrieve similar raagas + explain the difference*, and
*characteristic-phrase "tells" for faster recognition*) matches our planned learner/Explorer and
phrase-matching work.

## Bibliography

1. S. Gulati, J. Serrà, K. K. Ganguli, S. Şentürk, X. Serra. *Time-Delayed Melody Surfaces for
   Rāga Recognition.* ISMIR 2016. The TDMS feature.
2. S. Gulati. *Computational Approaches for Melodic Description in Indian Art Music Corpora.*
   PhD thesis, Universitat Pompeu Fabra, 2016.
3. J. Salamon, S. Gulati, X. Serra. *A Multipitch Approach to Tonic Identification in Indian
   Classical Music.* ISMIR 2012. The tonic method.
4. H. Narayanan. *Classifying Ragams in Carnatic Music with Machine Learning Models: A Shazam for
   South Indian Classical Music.* B.A. thesis, Harvard University, 2024. Reference implementation.
5. S. Madhusudhan, T. Beigi. *DEEPSRGM: Sequence Classification for Rāga Identification.* 2019.
   Sequence-model benchmark target.
6. S. Natesan, H. Beigi. *Carnatic Raga Identification System using Rigorous Time-Delay Neural
   Network.* Recognition Technologies Inc. Technical Report RTI-20240524-01, 2024. A TDNN+LSTM
   hybrid with **attention over *relative* frequency changes for shruti-invariance** (no explicit
   tonic estimation). Preliminary (676 recordings, no reported metrics), but the relative-pitch
   idea is worth revisiting for our **tonic/drone-robustness** work; it targets the exact failure
   mode (drone-less audio) where our explicit tonic estimation breaks.
7. M. Müller. *Fundamentals of Music Processing.* Springer, 2016. (chroma, CENS, STFT).
8. **Datasets:** *Indian Art Music Raga Recognition Dataset* (CompMusic / MTG-UPF): the
   Carnatic (CMD) and Hindustani (HMD) pitch and tonic features, CC-BY-4.0
   (doi:10.5281/zenodo.7278506), accessed via `mirdata` (`compmusic_raga`); its audio is a
   separate, access-restricted record. The raaga model and the reference swara profiles are built
   from these features; the Sa picker from drone and pitch features computed locally from the
   audio, which is never redistributed. The weights are released under CC-BY-4.0; that licence
   covers the weights, not the recordings they learned from. Saraga Carnatic
   (CompMusic / MTG-UPF, CC-BY-NC-SA) is used only for evaluation (tools/tonic_bench); nothing
   derived from it is in the live model or this repository.
9. **Libraries:** essentia (AGPL); librosa; xgboost. gradio is used only by the local demo.
