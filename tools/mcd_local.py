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
import csv
import os
import re
import subprocess
import sys
import tempfile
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


def check_snapshot(path, max_fail):
    """Return an error string if a written snapshot looks wrong (many failed points, or zeros), else ''.

    Blank cells are points where call_mcd returned an error. Zero pressure / temperature means MCD
    did not fill the requested extra variables (the driver already retries with "all" once; this is
    the backstop). Both would otherwise go unnoticed until the layer is built."""
    n = blank = zero = 0
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.reader(f)
        next(rd, None)
        for r in rd:
            n += 1
            if len(r) < 6 or not r[2].strip():
                blank += 1
                continue
            try:
                if float(r[2]) <= 0 or float(r[3]) <= 0:
                    zero += 1
            except ValueError:
                blank += 1
    if n and blank / n > max_fail:
        return f"{blank} of {n} points failed (call_mcd returned an error); check --mcd, the data folder and the build"
    if n and zero / n > max_fail:
        return f"{zero} of {n} points have zero temperature or pressure even with all extra variables requested; check that --mcd is the real MCD 6.2 source and data"
    return ""


def run_snapshot(binary, ddir, ls, lt, step, dest, allvars, max_fail):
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
    bad = check_snapshot(part, max_fail)
    if bad:
        return dest, False, bad + f" (left as {os.path.basename(part)} for inspection)", time.time() - t0
    os.replace(part, dest)
    tail = [ln for ln in r.stdout.splitlines() if "done:" in ln]
    note = " | ".join(ln.strip() for ln in r.stderr.splitlines() if "note:" in ln)
    return dest, True, ((tail[-1].strip() if tail else "") + ("  " + note if note else "")).strip(), time.time() - t0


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
    # write to a file, not stdout: MCD may print its own messages, which would misalign the rows
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "points.csv")
        cmd = [binary, ddir, f"{ls:g}", f"{lt:g}", "0", out] + (["all"] if allvars else [])
        r = subprocess.run(cmd, input=pts, capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit((r.stdout + r.stderr)[-800:])
        with open(out, newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
    if len(rows) - 1 != len(web):
        sys.exit(f"expected {len(web)} local points, got {len(rows) - 1}")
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
    ap.add_argument("--all", action="store_true", help="request every MCD extra variable from the start (slower); normally not needed, the driver switches to it by itself if the selective request returns 0")
    ap.add_argument("--max-fail", type=float, default=0.02,
                    help="reject a snapshot when more than this fraction of its points failed or are zero (default 0.02)")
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
        futs = [ex.submit(run_snapshot, a.bin, ddir, ls, lt, a.step, dest, a.all, a.max_fail) for ls, lt, dest in todo]
        for f in as_completed(futs):
            dest, ok, msg, dt = f.result()
            print(f"{'ok  ' if ok else 'FAIL'} {os.path.basename(dest)}  {dt:6.1f}s  {msg}")
            n += ok
    print(f"{n}/{len(todo)} written in {time.time() - t0:.0f}s -> {a.out}")
    if n != len(todo):
        sys.exit(1)


if __name__ == "__main__":
    main()
