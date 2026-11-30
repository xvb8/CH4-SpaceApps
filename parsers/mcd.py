"""Mars Climate Database snapshots -> aridity and salt deliquescence.

tools/mcd_fetch.py --grid writes one CSV per (Ls, local time) snapshot:  lat, lon, <label>...
where the labels are the server's own text ("Surface temperature (K)", ...). tools/mcd_snapshots.py
fetches a set of snapshots into data/real/mcd/<tag>_ls<LS>_lt<LT>.csv. This module reads them:

  aridity  mean over snapshots of the water-vapour column (kg/m2)
  salts    fraction of snapshots in which relative humidity (w.r.t. ice, Murphy & Koop 2005) from the
           near-surface vapour mixing ratio, surface pressure and temperature reaches a salt's
           deliquescence point while T is above its eutectic. Any one salt counts (union).

The salt table below is an ASSUMPTION (literature round numbers), kept in one place to be adjusted.
"""
from __future__ import annotations

import csv
import glob
import math
import os
import re

DEFAULT_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "real", "mcd")

# name: (eutectic/lowest liquid T in K, deliquescence relative humidity as a fraction)
SALTS = {"Ca(ClO4)2": (199.0, 0.50), "Mg(ClO4)2": (206.0, 0.50), "NaClO4": (236.0, 0.52)}

# first matching pattern wins, so the "column" and "mixing ratio" rows are tested before plain names
LABELS = [
    ("col_h2o", r"column"),
    ("vmr_h2o", r"mixing ratio|vmr"),
    ("ps", r"surface pressure|^ps\b"),
    ("tsurf", r"surface temperature|tsurf"),
    ("t", r"^temperature|^t\b"),
]
FILE_RE = re.compile(r"ls(\d+(?:\.\d+)?)_lt(\d+(?:\.\d+)?)", re.I)


def canon(label):
    low = label.lower()
    if "water" not in low and "h2o" not in low and any(w in low for w in ("column", "mixing")):
        return None                                   # dust/other columns
    for key, rx in LABELS:
        if re.search(rx, low):
            return key
    return None


def p_ice(T):
    """Saturation vapour pressure over ice, Pa (Murphy & Koop 2005)."""
    return math.exp(9.550426 - 5723.265 / T + 3.53068 * math.log(T) - 0.00728332 * T)


def rel_humidity(vmr, ps, T):
    return vmr * ps / p_ice(T)


def salt_flag(rh, T):
    return any(T >= te and rh >= drh for te, drh in SALTS.values())


def read_snapshot(path, unknown=None):
    """[(lat, lon180, {col_h2o, vmr_h2o, ps, t, tsurf})] for one CSV; blank cells are dropped."""
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.reader(f)
        header = next(rd)
        keys = [canon(h) if i >= 2 else None for i, h in enumerate(header)]
        if unknown is not None:
            unknown.update(h for h, k in zip(header[2:], keys[2:]) if k is None)
        for r in rd:
            try:
                lat, lon = float(r[0]), float(r[1])
            except (ValueError, IndexError):
                continue
            vals = {}
            for k, cell in zip(keys[2:], r[2:]):
                if k and cell.strip():
                    try:
                        vals[k] = float(cell)
                    except ValueError:
                        pass
            lon = (lon + 180.0) % 360.0 - 180.0
            rows.append((lat, lon, vals))
    return rows


class MCD:
    """Aggregates every snapshot CSV in a folder to per-point aridity / salts."""
    def __init__(self, folder=DEFAULT_FOLDER):
        self.snapshots = sorted(glob.glob(os.path.join(folder, "**", "*.csv"), recursive=True))
        self.unknown = set()
        self.points = {}        # (lat, lon) -> {"col": [..], "salt": [0/1 ..]}
        self.used = 0
        for p in self.snapshots:
            if not FILE_RE.search(os.path.basename(p)):
                continue
            self.used += 1
            for lat, lon, v in read_snapshot(p, self.unknown):
                a = self.points.setdefault((lat, lon), {"col": [], "salt": []})
                if "col_h2o" in v:
                    a["col"].append(v["col_h2o"])
                T = v.get("t", v.get("tsurf"))
                if T and T > 0 and "vmr_h2o" in v and "ps" in v:
                    a["salt"].append(1.0 if salt_flag(rel_humidity(v["vmr_h2o"], v["ps"], T), T) else 0.0)

    def spacing(self):
        """(dlat, dlon) of the sampled grid, from the points themselves."""
        lats = sorted({p[0] for p in self.points})
        lons = sorted({p[1] for p in self.points})
        d = lambda xs: min((b - a for a, b in zip(xs, xs[1:]) if b > a), default=None)
        return d(lats), d(lons)

    def at(self, lat, lon):
        """Nearest sampled point's {"aridity", "salts"} (None where it has no data)."""
        if not self.points:
            return None
        dlat, dlon = self.spacing()
        if not dlat or not dlon:
            key = min(self.points, key=lambda p: (p[0] - lat) ** 2 + (p[1] - lon) ** 2)
        else:
            lats = sorted({p[0] for p in self.points})
            lons = sorted({p[1] for p in self.points})
            la = min(lats, key=lambda x: abs(x - lat))
            lo = min(lons, key=lambda x: min(abs(x - lon), 360 - abs(x - lon)))
            key = (la, lo)
        a = self.points.get(key)
        if not a:
            return None
        return {"aridity": sum(a["col"]) / len(a["col"]) if a["col"] else None,
                "salts": sum(a["salt"]) / len(a["salt"]) if a["salt"] else None}
