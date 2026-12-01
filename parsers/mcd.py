"""Mars Climate Database snapshots -> aridity and salt deliquescence.

tools/mcd_fetch.py --grid writes one CSV per (Ls, local time) snapshot:  lat, lon, <label>...
where the labels are the server's own text ("Surface temperature (K)", ...). tools/mcd_snapshots.py
fetches a set of snapshots into data/real/mcd/<tag>_ls<LS>_lt<LT>.csv. This module reads them:

  aridity  mean over snapshots of the water-vapour column (kg/m2)
  salts    fraction of snapshots in which relative humidity (w.r.t. ice, Murphy & Koop 2005) from the
           near-surface vapour mixing ratio, surface pressure and temperature reaches a salt's
           deliquescence point while T is above its eutectic. Reported per salt (salts_ca, salts_mg,
           salts_na; compared salt with salt) and as the union of all three (salts, for display).
  temperature_min    lowest near-surface temperature over all snapshots (K)
  temperature_range  mean over seasons of (warmest - coldest local time) near-surface temperature (K)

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


SALT_KEYS = {"Ca(ClO4)2": "salts_ca", "Mg(ClO4)2": "salts_mg", "NaClO4": "salts_na"}


def salt_flags(rh, T):
    """{salt name: True if this salt can deliquesce at relative humidity rh and temperature T}."""
    return {name: (T >= te and rh >= drh) for name, (te, drh) in SALTS.items()}


def salt_flag(rh, T):
    return any(salt_flags(rh, T).values())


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
        self.points = {}        # (lat, lon) -> {"col": [..], "salt": [0/1 ..], "by": {salt: [0/1 ..]}, "t": {(ls, lt): K}}
        self.used = 0
        for p in self.snapshots:
            m = FILE_RE.search(os.path.basename(p))
            if not m:
                continue
            ls, lt = float(m.group(1)), float(m.group(2))
            self.used += 1
            for lat, lon, v in read_snapshot(p, self.unknown):
                a = self.points.setdefault((lat, lon), {"col": [], "salt": [], "by": {n: [] for n in SALTS}, "t": {}})
                if "col_h2o" in v:
                    a["col"].append(v["col_h2o"])
                T = v.get("t", v.get("tsurf"))
                if T and T > 0:
                    a["t"][(ls, lt)] = T
                if T and T > 0 and "vmr_h2o" in v and "ps" in v:
                    fl = salt_flags(rel_humidity(v["vmr_h2o"], v["ps"], T), T)
                    a["salt"].append(1.0 if any(fl.values()) else 0.0)
                    for n, f in fl.items():
                        a["by"][n].append(1.0 if f else 0.0)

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
        mean = lambda xs: sum(xs) / len(xs) if xs else None
        out = {"aridity": mean(a["col"]), "salts": mean(a["salt"]),
               "temperature_min": min(a["t"].values()) if a["t"] else None, "temperature_range": None}
        for n, key in SALT_KEYS.items():
            out[key] = mean(a["by"][n])
        by_ls = {}
        for (ls, lt), T in a["t"].items():
            by_ls.setdefault(ls, []).append(T)
        spans = [max(ts) - min(ts) for ts in by_ls.values() if len(ts) >= 2]
        out["temperature_range"] = mean(spans)
        return out
