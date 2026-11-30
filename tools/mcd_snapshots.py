#!/usr/bin/env python3
"""Fetch a set of Mars Climate Database snapshots for the aridity and salts criteria.

One snapshot = one (Ls, local time) grid CSV written by tools/mcd_fetch.py. The default is
4 seasons x 4 local times = 16 snapshots on a 10 x 20 degree grid (342 points each, 4 variables
per request), skipped when the file already exists, so it can be stopped and resumed.

    python tools/mcd_snapshots.py --delay 0.3
    python tools/mcd_snapshots.py --ls 0 90 180 270 --lt 0 6 12 18 --latstep 10 --lonstep 20
Output: data/real/mcd/mcd_ls<LS>_lt<LT>.csv  (read by parsers/mcd.py, used by build_mars_grid.py --layers mcd)
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ls", type=float, nargs="+", default=[0, 90, 180, 270])
    ap.add_argument("--lt", type=float, nargs="+", default=[0, 6, 12, 18])
    ap.add_argument("--latstep", type=float, default=10)
    ap.add_argument("--lonstep", type=float, default=20)
    ap.add_argument("--delay", type=float, default=0.3)
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "real", "mcd"))
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    n = 0
    for ls in a.ls:
        for lt in a.lt:
            dest = os.path.join(a.out, f"mcd_ls{ls:g}_lt{lt:g}.csv")
            if os.path.exists(dest) and os.path.getsize(dest) > 0:
                print(f"have {os.path.basename(dest)}")
                continue
            cmd = [sys.executable, os.path.join(HERE, "mcd_fetch.py"), "--grid",
                   "--latmin", str(-90 + a.latstep / 2), "--latmax", str(90 - a.latstep / 2), "--latstep", str(a.latstep),
                   "--lonmin", str(-180 + a.lonstep / 2), "--lonmax", str(180 - a.lonstep / 2), "--lonstep", str(a.lonstep),
                   "--var", "t", "--var", "ps", "--var", "col_h2ovapor", "--var", "vmr_h2o",
                   "--ls", str(ls), "--localtime", str(lt), "--delay", str(a.delay), "--out", dest + ".part"]
            print(f"== Ls {ls:g}  LT {lt:g}")
            if subprocess.call(cmd) == 0:
                os.replace(dest + ".part", dest)
                n += 1
            else:
                print("  failed; rerun to resume", file=sys.stderr)
    print(f"{n} snapshot(s) fetched")


if __name__ == "__main__":
    main()
