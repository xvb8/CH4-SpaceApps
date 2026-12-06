#!/usr/bin/env python3
"""Write the Mars Climate Database snapshots from a LOCAL copy of MCD 6.2 (no web requests).

Same output as tools/mcd_snapshots.py: one CSV per (Ls, local time), in the format parsers/mcd.py reads.
Runs the Fortran driver tools/mcd_local.f90 (build it once with tools/mcd_local_build.sh), several
snapshots at a time. Run it inside WSL / Linux, with the repo on /mnt/c is fine:

    bash tools/mcd_local_build.sh ~/MCD_6.2
    python3 tools/mcd_local.py --mcd ~/MCD_6.2 --step 2.5

Resumable: a snapshot whose CSV already exists is skipped. Default output folder is
data/real/mcd_local; parsers/mcd.py reads data/real/mcd, so swap the folders when it finishes.

Check against a web snapshot first (a few seconds, one snapshot):
    python3 tools/mcd_local.py --mcd ~/MCD_6.2 --compare data/real/mcd/mcd_ls0_lt12.csv
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_BIN = os.path.join(HERE, "_mcd_local", "mcd_local")
FILE_RE = re.compile(r"ls(\d+(?:\.\d+)?)_lt(\d+(?:\.\d+)?)", re.I)


def data_dir(mcd):
    d = os.path.join(os.path.expanduser(mcd), "data")
    if not os.path.isdir(os.path.join(d, "clim_aveEUV")):
        sys.exit(f"{d}/clim_aveEUV not found: --mcd must be the MCD_6.2 folder (the one holding data/ and mcd/)")
    d = os.path.abspath(d) + "/"
    if len(d) > 100:
        sys.exit(f"MCD data path is {len(d)} characters and the Fortran code allows 100. Copy MCD_6.2 to a shorter path, e.g. ~/MCD_6.2")
    return d


def run_snapshot(binary, ddir, ls, lt, step, dest, allvars):
    part = dest + ".part"
    cmd = [binary, ddir, f"{ls:g}", f"{lt:g}", f"{step:g}", part] + (["all"] if allvars else [])
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        return dest, False, (r.stdout + r.stderr)[-600:], time.time() - t0
    want = round(180 / step) * round(360 / step) + 1
    with open(part, encoding="utf-8") as f:
        n = sum(1 for _ in f)
    if n != want:
        return dest, False, f"expected {want} lines, got {n}", time.time() - t0
    os.replace(part, dest)
    tail = [ln for ln in r.stdout.splitlines() if "done:" in ln]
    return dest, True, tail[-1].strip() if tail else "", time.time() - t0


def compare(binary, ddir, path, allvars):
    """Re-query the points of one web-fetched snapshot locally and print how the numbers differ."""
    sys.path.insert(0, ROOT)
    from parsers.mcd import FILE_RE as FR, read_snapshot
    m = FR.search(os.path.basename(path))
    if not m:
        sys.exit("file name must contain ls<LS>_lt<LT>")
    ls, lt = float(m.group(1)), float(m.group(2))
    web = read_snapshot(path)
    pts = "".join(f"{la} {lo}\n" for la, lo, _ in web)
    cmd = [binary, ddir, f"{ls:g}", f"{lt:g}", "0", "-"] + (["all"] if allvars else [])
    r = subprocess.run(cmd, input=pts, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit((r.stdout + r.stderr)[-800:])
    import csv
    import io
    rows = list(csv.reader(io.StringIO(r.stdout)))
    keys = ["t", "ps", "col_h2o", "vmr_h2o"]
    local = [dict(zip(keys, (float(c) if c.strip() else None for c in row[2:6]))) for row in rows[1:]]
    print(f"{os.path.basename(path)}: {len(web)} web points, Ls {ls:g}, LT {lt:g}")
    for k in keys:
        rel = []
        for (_, _, w), l in zip(web, local):
            if k in w and l.get(k) is not None and w[k] != 0:
                rel.append(abs(l[k] - w[k]) / abs(w[k]))
        if rel:
            rel.sort()
            print(f"  {k:8s} n={len(rel):4d}  median rel diff {rel[len(rel)//2]:.2%}   max {rel[-1]:.2%}")
        else:
            print(f"  {k:8s} no comparable values")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mcd", required=True, help="path to the MCD_6.2 folder (inside WSL/Linux)")
    ap.add_argument("--bin", default=DEFAULT_BIN)
    ap.add_argument("--step", type=float, default=2.5, help="grid step in degrees; must divide 180 and 360")
    ap.add_argument("--ls", type=float, nargs="+", default=[0, 90, 180, 270])
    ap.add_argument("--lt", type=float, nargs="+", default=[0, 6, 12, 18])
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "real", "mcd_local"))
    ap.add_argument("--jobs", type=int, default=4, help="snapshots run at the same time (each loads MCD data)")
    ap.add_argument("--all", action="store_true", help="request every MCD extra variable (slower); use if values come back 0")
    ap.add_argument("--compare", help="a web-fetched snapshot CSV to compare against, then stop")
    a = ap.parse_args(argv)

    if not os.path.isfile(a.bin):
        sys.exit(f"{a.bin} not found: run  bash tools/mcd_local_build.sh {a.mcd}  first")
    ddir = data_dir(a.mcd)
    if a.compare:
        return compare(a.bin, ddir, a.compare, a.all)

    if 180 % a.step or 360 % a.step:
        sys.exit("--step must divide 180 and 360 (1, 2, 2.5, 5 ...)")
    os.makedirs(a.out, exist_ok=True)
    todo = []
    for ls in a.ls:
        for lt in a.lt:
            dest = os.path.join(a.out, f"mcd_ls{ls:g}_lt{lt:g}.csv")
            if os.path.exists(dest) and os.path.getsize(dest) > 0:
                print(f"have {os.path.basename(dest)}")
            else:
                todo.append((ls, lt, dest))
    print(f"{len(todo)} snapshot(s) to write at {a.step:g} deg ({round(180/a.step) * round(360/a.step)} points each), {a.jobs} at a time")
    t0 = time.time()
    n = 0
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        futs = [ex.submit(run_snapshot, a.bin, ddir, ls, lt, a.step, dest, a.all) for ls, lt, dest in todo]
        for f in as_completed(futs):
            dest, ok, msg, dt = f.result()
            print(f"{'ok  ' if ok else 'FAIL'} {os.path.basename(dest)}  {dt:6.1f}s  {msg}")
            n += ok
    print(f"{n}/{len(todo)} written in {time.time() - t0:.0f}s -> {a.out}")
    if n != len(todo):
        sys.exit(1)


if __name__ == "__main__":
    main()
