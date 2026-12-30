"""Fetch the open datasets the project trains or tests with: resumable, idempotent, logged.

    python -u -m tools.fetch_data list
    python -u -m tools.fetch_data get musan but_reverb [--hours 10]

Each file downloads to <name>.part with HTTP Range requests, so a dropped connection, a killed run or a reboot
continues where it stopped. The finished file must have the size the source publishes. Archives are then unpacked
once, with tarfile's "data" filter (no paths outside the folder, no links out, no device files), and a marker
records which archive was unpacked, so a rerun does nothing even if the archive was deleted to save space. Progress
goes to stdout, unbuffered, about every 100 MB. --hours stops cleanly after that long, keeping the partial file for
the next run.

Everything lands in data/augment/ (gitignored). The audio is CC BY 4.0 and stays on this machine.
"""
from __future__ import annotations

import argparse
import http.client
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from raaga_id.config import ROOT

AUGMENT = ROOT / "data" / "augment"
CHUNK = 1 << 20
LOG_EVERY = 100 << 20
MARKER = ".extracted"
SOURCES = {
    "musan": {"url": "https://openslr.elda.org/resources/17/musan.tar.gz", "size": 11086114085,
              "file": "musan.tar.gz", "into": "musan", "licence": "CC BY 4.0 (OpenSLR 17)"},
    "but_reverb": {"url": "http://merlin.fit.vutbr.cz/ReverbDB/BUT_ReverbDB_rel_19_06_RIR-Only.tgz", "size": 9308593693,
                   "file": "BUT_ReverbDB_rel_19_06_RIR-Only.tgz", "into": "but_reverb",
                   "licence": "CC BY 4.0 (BUT Speech@FIT Reverb Database)"},
}


class _Stop(Exception):
    pass


def _remote_size(url: str) -> int | None:
    req = urllib.request.Request(url, headers={"Range": "bytes=0-0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        cr = r.headers.get("Content-Range", "")
        if "/" in cr and cr.rsplit("/", 1)[1].isdigit():
            return int(cr.rsplit("/", 1)[1])
        return int(r.headers["Content-Length"]) if r.status == 200 and r.headers.get("Content-Length") else None


def download(url: str, dest: Path, size: int | None = None, retries: int = 20, retry_delay: float = 10.0,
             deadline: float | None = None, log=print) -> Path:
    """dest, complete. size None asks the server. Reuses dest.part; raises ValueError on a size mismatch."""
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    if dest.exists() and (size is None or dest.stat().st_size == size):
        log(f"{dest.name}: already complete ({dest.stat().st_size / 1e9:.2f} GB)")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    size = size or _remote_size(url)
    if size is None:
        raise ValueError(f"{url}: the server does not say how big the file is")
    failures, t0 = 0, time.time()
    while True:
        have = part.stat().st_size if part.exists() else 0
        if have > size:
            raise ValueError(f"{part.name} is {have} bytes, larger than the expected {size}")
        if have == size:
            break
        try:
            req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"})
            with urllib.request.urlopen(req, timeout=120) as r:
                if r.status == 200 and have:
                    raise ValueError(f"{url}: the server ignored the Range request")
                last_log, start_have, start_t = have, have, time.time()
                with open(part, "ab") as fh:
                    while chunk := r.read(CHUNK):
                        fh.write(chunk)
                        have += len(chunk)
                        if have - last_log >= LOG_EVERY:
                            rate = (have - start_have) / max(time.time() - start_t, 1e-6)
                            log(f"{dest.name}: {have / 1e9:.2f} of {size / 1e9:.2f} GB, {rate / 1e6:.2f} MB/s, "
                                f"about {(size - have) / max(rate, 1) / 3600:.1f} h left")
                            last_log = have
                        if deadline and time.time() > deadline:
                            raise _Stop
            failures = 0
        except _Stop:
            log(f"{dest.name}: time limit reached at {have / 1e9:.2f} GB; the next run continues from here")
            return part
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:          # a client error (416, 404, 403) will not fix itself
                raise ValueError(f"{url}: HTTP {e.code} at {have} of {size} bytes") from e
            failures += 1
            if failures > retries:
                raise
            wait = min(retry_delay * 2 ** (failures - 1), 600)
            log(f"{dest.name}: HTTP {e.code} at {have / 1e9:.2f} GB, retry {failures} in {wait:.0f} s")
            time.sleep(wait)
        except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError) as e:
            failures += 1
            if failures > retries:
                raise
            wait = min(retry_delay * 2 ** (failures - 1), 600)
            log(f"{dest.name}: {e.__class__.__name__} at {have / 1e9:.2f} GB, retry {failures} in {wait:.0f} s")
            time.sleep(wait)
    if part.stat().st_size != size:
        raise ValueError(f"{part.name}: {part.stat().st_size} bytes, expected {size}")
    part.rename(dest)
    log(f"{dest.name}: done, {size / 1e9:.2f} GB in {(time.time() - t0) / 3600:.1f} h")
    return dest


def unpacked(dest: Path, name: str, size: int) -> bool:
    """Has the archive with this name and size already been unpacked into dest?"""
    marker = Path(dest) / MARKER
    return marker.exists() and marker.read_text().strip() == f"{name} {size}"


def extract(archive: Path, dest: Path, log=print) -> bool:
    """Unpack once (True if it did work). The marker holds the archive's name and size."""
    archive, dest = Path(archive), Path(dest)
    size = archive.stat().st_size
    if unpacked(dest, archive.name, size):
        log(f"{archive.name}: already unpacked into {dest}")
        return False
    dest.mkdir(parents=True, exist_ok=True)
    log(f"{archive.name}: unpacking into {dest}")
    with tarfile.open(archive) as t:
        t.extractall(dest, filter="data")
    (dest / MARKER).write_text(f"{archive.name} {size}\n")
    log(f"{archive.name}: unpacked")
    return True


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    g = sub.add_parser("get")
    g.add_argument("names", nargs="+", choices=sorted(SOURCES))
    g.add_argument("--hours", type=float, help="stop cleanly after this long; the next run continues")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for name, s in SOURCES.items():
            print(f"{name:11s} {s['licence']:45s} {s['url']}")
        return
    deadline = time.time() + a.hours * 3600 if a.hours else None
    for name in a.names:
        s = SOURCES[name]
        if unpacked(AUGMENT / s["into"], s["file"], s["size"]):
            print(f"{name}: already unpacked, nothing to do")
            continue
        got = download(s["url"], AUGMENT / "downloads" / s["file"], size=s["size"], deadline=deadline)
        if got.name.endswith(".part"):
            sys.exit(0)
        extract(got, AUGMENT / s["into"])


if __name__ == "__main__":
    main(sys.argv[1:])
