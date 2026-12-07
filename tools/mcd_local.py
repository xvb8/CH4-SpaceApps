#!/usr/bin/env python3
"""Mars Climate Database snapshots from a LOCAL MCD 6.2 install (no web requests), at any grid step.

Run it inside WSL/Linux (it needs gfortran and the NetCDF-Fortran library). It compiles
tools/mcd_local.f90 against MCD.F90, then writes one CSV per (Ls, local time) with the same layout
and file names as tools/mcd_snapshots.py, into data/real/mcd_local/ by default:

    sudo apt install -y gfortran libnetcdff-dev python3
    python3 tools/mcd_local.py --mcd /mnt/c/Users/kkris/Documents/mcd_local/MCD_6.2 --step 2.5 --jobs 6

Cells are centred (e.g. -88.75 ... 88.75 at 2.5 deg), matching the 2.5 deg Mars grid. Variables: air
temperature 10 m above the surface, surface pressure, water-vapour column and mixing ratio (high
resolution on, climatology dust scenario) - the same quantities the web fetcher used.
Then:  python tools/build_mars_grid.py --step 2.5 --layers mcd --mcd-dir data/real/mcd_local
"""
import argparse
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def build(mcd_src, exe):
    inc = os.environ.get("NETCDF_INC", "/usr/include")
    cmd = ["gfortran", "-O2", "-I" + inc, "-J", os.path.dirname(exe), os.path.join(mcd_src, "MCD.F90"),
           os.path.join(HERE, "mcd_local.f90"), "-lnetcdff", "-lnetcdf", "-o", exe]
    print(" ".join(cmd))
    subprocess.check_call(cmd)


def run(exe, dset, ls, lt, a, dest):
    req = (f"{dset}\n{ls:g} {lt:g} {a.alt:g} {a.hires} {a.scenario}\n"
           f"{-90 + a.step / 2:g} {90 - a.step / 2:g} {a.step:g} {-180 + a.step / 2:g} {180 - a.step / 2:g} {a.step:g}\n")
    with open(dest + ".part", "w", encoding="utf-8") as f:
        r = subprocess.run([exe], input=req, text=True, stdout=f, stderr=subprocess.PIPE)
    if r.returncode:
        print(f"Ls {ls:g} LT {lt:g} failed:\n{r.stderr[-500:]}", file=sys.stderr)
        return False
    os.replace(dest + ".part", dest)
    print(f"wrote {os.path.basename(dest)}")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mcd", required=True, help="MCD_6.2 folder (contains data/ and mcd/)")
    ap.add_argument("--step", type=float, default=2.5)
    ap.add_argument("--ls", type=float, nargs="+", default=[0, 90, 180, 270])
    ap.add_argument("--lt", type=float, nargs="+", default=[0, 6, 12, 18])
    ap.add_argument("--alt", type=float, default=10.0, help="metres above the local surface")
    ap.add_argument("--hires", type=int, default=1)
    ap.add_argument("--scenario", type=int, default=1, help="1 = climatology, average solar EUV")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "real", "mcd_local"))
    a = ap.parse_args()
    if 180 % a.step or 360 % a.step:
        ap.error("--step must divide 180 and 360")
    dset = os.path.join(os.path.abspath(a.mcd), "data") + "/"
    if len(dset) > 100:
        ap.error(f"data path is {len(dset)} characters; MCD allows 100. Copy MCD_6.2 to a shorter path.")
    os.makedirs(a.out, exist_ok=True)
    exe = os.path.join(os.path.expanduser("~"), ".cache", "mcd_local", "mcd_local")
    os.makedirs(os.path.dirname(exe), exist_ok=True)
    build(os.path.join(os.path.abspath(a.mcd), "mcd"), exe)
    jobs = []
    for ls in a.ls:
        for lt in a.lt:
            dest = os.path.join(a.out, f"mcd_ls{ls:g}_lt{lt:g}.csv")
            if os.path.exists(dest) and os.path.getsize(dest) > 0:
                print(f"have {os.path.basename(dest)}")
            else:
                jobs.append((ls, lt, dest))
    with ThreadPoolExecutor(a.jobs) as ex:
        ok = list(ex.map(lambda j: run(exe, dset, j[0], j[1], a, j[2]), jobs))
    print(f"{sum(ok)} of {len(jobs)} snapshot(s) written to {a.out}")
    sys.exit(0 if all(ok) else 1)


if __name__ == "__main__":
    main()
