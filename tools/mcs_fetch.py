#!/usr/bin/env python3
"""mcs_fetch.py -- fetch Mars Climate Sounder (MCS) DDR tables on demand.

Unlike MOLA, MCS is NOT tiled by place. The PDS Atmospheres archive is organised by
time: one ASCII table per 4 hours, named yyyymmddhh_DDR.TAB (+ detached .LBL), with
hh in 00, 04, 08, 12, 16, 20 UT, and each table holds the profiles from only ~2 orbits,
i.e. a narrow ground-track swath. So "the file for this location" does not exist; what
you choose is WHEN. To cover the globe you need all six tables of a day (~36 MB), and to
average over seasons you sample days spread through a Mars year.

    # every table of one day
    python tools/mcs_fetch.py --date 2017-03-01 --out data/real/pds_mcs

    # one full day roughly every 29 days through Mars year 33 (24 days, ~0.9 GB)
    python tools/mcs_fetch.py --my 33 --samples 24 --out data/real/pds_mcs

    # just show what would be downloaded
    python tools/mcs_fetch.py --my 33 --samples 24 --list-only

tools/build_mars_grid.py calls fetch_day() itself (--fetch) and deletes each day's
tables after reducing them, so only the small grid is kept.

Archive layout (https://atmos.nmsu.edu/PDS/data/):
    MROM_<vol>/DATA/<yyyy>/<yyyymm>/<yyyymmdd>/<yyyymmddhh>_DDR.{TAB,LBL}
    MROM_<vol>/LABEL/MCS_DDR1.FMT, MCS_DDR2.FMT   (column definitions; needed by the parser)
One volume per Earth month starting at MROM_2001 (2006-09). The mapping drifts where
months have no data, so the volume is found by probing and cached in <out>/.volumes.json.

This module could not be checked against the live server from the sandbox it was
written in; the URL layout comes from the archive's own documentation. If a download
404s, run with --list-only and compare the URL to the archive in a browser.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mola_fetch  # noqa: E402  (shared resumable downloader)

# MCS_BASE_URL lets you point at a mirror (or a local test server).
BASE = (os.environ.get("MCS_BASE_URL") or "https://atmos.nmsu.edu/PDS/data").rstrip("/")
HOURS = (0, 4, 8, 12, 16, 20)
ARCHIVE_START = dt.date(2006, 9, 24)
MY_LENGTH_DAYS = 686.98
MY34_START = dt.date(2018, 5, 26)      # Ls 0 of Mars year 34
FMT_NAMES = ("MCS_DDR1.FMT", "MCS_DDR2.FMT")
UA = "CH4-SpaceApps/1.0 (MCS fetcher)"


# ------------------------------------------------------------------- names / dates
def stems(day: dt.date, hours=HOURS) -> list[str]:
    return [f"{day:%Y%m%d}{h:02d}_DDR" for h in hours]


def mars_year_start(my: int) -> dt.date:
    return MY34_START + dt.timedelta(days=round((my - 34) * MY_LENGTH_DAYS))


def sample_dates(my: int, n: int) -> list[dt.date]:
    """n days evenly spread through Mars year `my` (so every season is represented)."""
    start = mars_year_start(my)
    return [start + dt.timedelta(days=int(i * MY_LENGTH_DAYS / n)) for i in range(n)]


def volume_candidates(day: dt.date) -> list[int]:
    """Most likely volume numbers for a date, best first (see module docstring)."""
    months = (day.year - 2006) * 12 + (day.month - 9)            # 0 for 2006-09
    base = 2001 + months
    return [base, base - 1, base - 2, base - 3, base + 1, base - 4]


def day_url(vol: int, day: dt.date, stem: str, ext: str) -> str:
    return f"{BASE}/MROM_{vol}/DATA/{day:%Y}/{day:%Y%m}/{day:%Y%m%d}/{stem}.{ext}"


def fmt_urls(vol: int) -> list[str]:
    """Where a PDS3 volume keeps format files; the first that exists is used."""
    return [f"{BASE}/MROM_{vol}/LABEL/{{n}}", f"{BASE}/MROM_{vol}/DATA/{{n}}",
            f"{BASE}/MROM_{vol}/CATALOG/{{n}}", f"{BASE}/MROM_{vol}/{{n}}"]


# --------------------------------------------------------------------- http helpers
LAST_ERROR = ""   # why the most recent exists() call said no (shown when a volume is not found)


def exists(url: str) -> bool:
    """True if the URL answers. Tries HEAD, then a 1-byte ranged GET, because some servers
    refuse HEAD. The reason for a failure is kept in LAST_ERROR."""
    global LAST_ERROR
    for method, extra in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        try:
            req = urllib.request.Request(url, method=method, headers={"User-Agent": UA, **extra})
            with urllib.request.urlopen(req, timeout=30) as r:
                if 200 <= r.status < 300:
                    return True
                LAST_ERROR = f"{method} {url} -> HTTP {r.status}"
        except urllib.error.HTTPError as e:
            LAST_ERROR = f"{method} {url} -> HTTP {e.code} {e.reason}"
            if e.code == 404:          # definitely not there; no point trying GET
                return False
        except (urllib.error.URLError, OSError) as e:
            LAST_ERROR = f"{method} {url} -> {type(e).__name__}: {getattr(e, 'reason', e)}"
    return False


def resolve_volume(day: dt.date, cache_file: Path | None = None) -> int | None:
    """Volume number holding `day`, probing candidates and remembering the answer per month."""
    key = f"{day:%Y-%m}"
    cache = {}
    if cache_file and cache_file.exists():
        try:
            cache = json.loads(cache_file.read_text())
        except ValueError:
            cache = {}
    if key in cache:
        return cache[key]
    probe = stems(day)[0]
    tried = []
    for vol in volume_candidates(day):
        tried.append(day_url(vol, day, probe, "LBL"))
        if exists(day_url(vol, day, probe, "LBL")) or any(exists(day_url(vol, day, s, "LBL")) for s in stems(day)[1:]):
            cache[key] = vol
            if cache_file:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(cache, indent=1))
            return vol
    print(f"  no volume found for {day}. Tried (first hour only shown):", *tried, sep="\n    ", file=sys.stderr)
    print(f"  last response: {LAST_ERROR or 'n/a'}", file=sys.stderr)
    return None


# ------------------------------------------------------------------------ fetching
def fetch_formats(vol: int, out: Path) -> list[Path]:
    """Download MCS_DDR1.FMT / MCS_DDR2.FMT once (they are the same in every volume of a version)."""
    out.mkdir(parents=True, exist_ok=True)
    got = []
    for name in FMT_NAMES:
        dest = out / name
        if dest.exists() and dest.stat().st_size > 0:
            got.append(dest)
            continue
        for tmpl in fmt_urls(vol):
            url = tmpl.format(n=name)
            if exists(url) and mola_fetch.stream_download(url, dest):
                got.append(dest)
                break
        else:
            print(f"  could not find {name} in MROM_{vol}; download it from the archive's LABEL "
                  f"folder into {out} by hand", file=sys.stderr)
    return got


def fetch_day(day: dt.date, out, hours=HOURS, list_only: bool = False) -> list[Path]:
    """Download every DDR table of one UT day; returns the .LBL paths that arrived.

    Missing hours (gaps in the record) are skipped with a note, not treated as errors.
    """
    out = Path(out)
    vol = resolve_volume(day, out / ".volumes.json")
    if vol is None:
        print(f"{day}: no MCS volume found (outside the archive, or a data gap)", file=sys.stderr)
        return []
    if not list_only:
        fetch_formats(vol, out)
    labels = []
    for stem in stems(day, hours):
        urls = {ext: day_url(vol, day, stem, ext) for ext in ("LBL", "TAB")}
        if list_only:
            print(f"{stem}: {urls['TAB']}")
            labels.append(out / f"{day:%Y%m%d}" / f"{stem}.LBL")
            continue
        folder = out / f"{day:%Y%m%d}"
        folder.mkdir(parents=True, exist_ok=True)
        ok = True
        for ext, url in urls.items():
            dest = folder / f"{stem}.{ext}"
            want = mola_fetch.head_size(url)
            have = dest.stat().st_size if dest.exists() else 0
            if have and (want is None or have == want):
                continue
            if want is None and not exists(url):
                ok = False
                break
            if not mola_fetch.stream_download(url, dest):
                ok = False
                break
        if ok:
            labels.append(folder / f"{stem}.LBL")
        else:
            print(f"  {stem}: not available, skipped", file=sys.stderr)
    return labels


def remove_day(day: dt.date, out) -> None:
    """Delete one day's downloaded tables (the format files stay)."""
    folder = Path(out) / f"{day:%Y%m%d}"
    if folder.is_dir():
        for p in folder.iterdir():
            p.unlink()
        folder.rmdir()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", nargs="+", metavar="YYYY-MM-DD", help="UT day(s) to fetch")
    ap.add_argument("--my", type=int, help="Mars year to sample (e.g. 33)")
    ap.add_argument("--samples", type=int, default=24, help="days to sample through that Mars year (default 24)")
    ap.add_argument("--hours", type=int, nargs="+", default=list(HOURS), help="UT start hours (default all six)")
    ap.add_argument("--out", default="data/real/pds_mcs")
    ap.add_argument("--list-only", action="store_true", help="print URLs, download nothing")
    args = ap.parse_args(argv)

    days = [dt.date.fromisoformat(d) for d in (args.date or [])]
    if args.my is not None:
        days += sample_dates(args.my, args.samples)
    if not days:
        ap.error("give --date or --my")
    n = 0
    for day in days:
        if day < ARCHIVE_START:
            print(f"{day}: before the MCS record starts ({ARCHIVE_START})", file=sys.stderr)
            continue
        n += len(fetch_day(day, args.out, tuple(args.hours), args.list_only))
    print(f"\n{n} table(s) {'listed' if args.list_only else 'ready'} in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
