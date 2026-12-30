# Governance

twelveswaras is a **non-commercial, open-source public good**, built as an open commons:
the code, the model and the reference data are all public, and the point is that anyone can
use, check, fork or build on them.

## Stewardship

Maintained by Sathya Sankaran in the [`twelveswaras`](https://github.com/twelveswaras) GitHub
organisation, so the project and its commons stay independent of any one employer or company.

## Licensing

- **Code**: MIT. The recognizer bundles AGPL `essentia`, so the deployed recognizer carries
  AGPL obligations, satisfied because we publish all source.
- **Contributor commons**: CC-BY-4.0, in a repo kept **separate** from
  Saraga-derived artifacts so it stays cleanly reusable.
- **Model weights**: CC-BY-4.0. The licence covers what we publish (the code and the weights), not
  the recordings the models learned from. Those keep their own terms, are never redistributed here,
  and no rights in them are granted. Training data today: the raaga model on the Indian Art Music
  Raga Recognition Dataset's pitch and tonic features (CC-BY-4.0, doi:10.5281/zenodo.7278506); the
  Sa picker on drone and pitch features computed locally from that dataset's audio (an
  access-restricted record, doi:10.5281/zenodo.7278511). Saraga (CC-BY-NC-SA) is used for evaluation
  only (the tonic benchmark); nothing derived from it is in the live model or this repository.

## Contribution & consent

- **Anonymous by default**: no login required to contribute. Dedup via `audio_sha256`;
  `contributor_id` is an optional, non-PII pseudonym; an optional handle only for those
  who want attribution.
- **Rights gate**: a clip is only accepted if the contributor affirms it is their own
  performance / they have the right to share it under the chosen license.

## Verification

A clip can train a model once the person who performed it, or holds its rights, has named its
raaga. They know what they played or sang, so their label is trusted without a vote. A clip the
model already recognised as the raaga they named is trusted too.

Anyone may still dispute a label. A disputed clip leaves training and goes to an expert queue
(Sathya and a small trusted circle). Community votes promote a clip at **≥3 agree AND ≥80%
agreement** (configurable in `raaga_id/config.py`); no voting page is live yet.

Contributed clips are also scored as a real-world test before each retrain, so we can see how the
model does on recordings from the people who use it.

## Moderation

None needed for v0. v1 adds: rights gate + dedup + quarantine (`split=pending`) +
per-pseudonym rate-limit + manual flag/reject + a melody-energy junk filter.
