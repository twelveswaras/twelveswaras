"""Mark contributions for the use they are kept for, so they stop waiting for a review.

    python -m pipeline.shelve_commons            # dry run: say what would be marked
    python -m pipeline.shelve_commons --apply    # write the marks to D1

Every new contribution starts with split = 'pending', which the ops dashboard shows as waiting. This gives each usable
one a use, in the same column:
  * test   its raaga is one the model knows: it measures the recogniser.
  * held   its raaga is not in the model yet: kept until there are enough clips to add it. Once the raaga is a class,
           the next run moves the clip to 'test'.
What still needs a person (disputed, rights not attested, no raaga or tradition) stays pending. Only the mark changes:
the audio and every other column stay as they are, and a clip already marked train, val, test or rejected is not touched.
"""
from __future__ import annotations

import argparse

from pipeline import pull_commons as pc

USES = {pc.TRAIN: "test", pc.VOCAB_GROWTH: "held"}


def use_for(row: dict, dual_classes: set[str], vocab: dict | None = None) -> str | None:
    """The new mark for one contribution, or None to leave it as it is."""
    now = row.get("split") or "pending"
    if now not in ("pending", "held"):
        return None
    use = USES.get(pc.classify(row, dual_classes, pulled=set(), vocab=vocab)[0])
    return None if use == now else use


def update_sql(ids_by_use: dict[str, list[int]]) -> str:
    return " ".join(
        f"UPDATE contributions SET split = '{use}' WHERE id IN ({', '.join(str(int(i)) for i in ids)}) "
        "AND COALESCE(NULLIF(split, ''), 'pending') IN ('pending', 'held');"
        for use, ids in ids_by_use.items() if ids)


def main() -> None:
    ap = argparse.ArgumentParser(description="Mark contributions for the use they are kept for.")
    ap.add_argument("--apply", action="store_true", help="write the marks to D1 (default: dry run)")
    args = ap.parse_args()

    vocab, dual, rows = pc.load_raagas(), pc.load_dual_classes(), pc.d1_rows()
    marks: dict[str, list[int]] = {"test": [], "held": []}
    for r in rows:
        use = use_for(r, dual, vocab)
        if use:
            marks[use].append(r["id"])
            print(f"  #{r['id']:<3} {(r.get('raaga') or '?'):22} -> {use}")
        elif (r.get("split") or "pending") == "pending":
            print(f"  #{r['id']:<3} {(r.get('raaga') or '?'):22} stays pending: "
                  f"{pc.classify(r, dual, set(), vocab)[1]}")
    print(f"{len(rows)} contributions: {len(marks['test'])} to mark test, {len(marks['held'])} to mark held")
    sql = update_sql(marks)
    if not sql:
        return
    if not args.apply:
        print("dry run: pass --apply to write the marks")
        return
    cp = pc._wrangler(["d1", "execute", pc.D1_DATABASE, "--remote", "--json", "--command", sql])
    if cp.returncode != 0:
        raise SystemExit(f"D1 update failed:\n{cp.stderr or cp.stdout}")
    print("marked")


if __name__ == "__main__":
    main()
