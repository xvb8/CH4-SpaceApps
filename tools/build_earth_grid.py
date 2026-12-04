#!/usr/bin/env python3
"""build_earth_grid.py -- dense Earth grid for "any latitude / longitude" analog search.

Instead of ranking 30 hand-picked sites, the app ranks every land cell of a regular grid, each cell
filled from a continuous Earth dataset, in the SAME raw units the Mars grid uses (so Mars and Earth
are scored on one scale). Output: data/earth_grid.json
    {"columns": ["lat","lon", <criteria...>], "step_deg": s, "points": [[lat, lon, v1, ...], ...]}
Only land cells are kept (a cell is land when its centre or any of four quarter points is inside the
outlines in data/earth_coastlines.json). A criterion with no source stays null and is skipped by the scorer.

Layers (what feeds what):
  power       NASA POWER climatology  -> temperature (K, annual mean 2 m air), topography (m)
              fetched per cell on demand (--fetch), cached in data/real/nasa_power/grid/, resumable
  permafrost  ESA CCI permafrost PFR  -> ice and, as a stand-in, periglacial (0-1 permafrost fraction, 25-85 N); then Gruber 2012 PZI for the remaining cells (60 S-90 N)
  era5        ERA5 via ECMWF ARCO     -> aridity (mean total-column water vapour, kg/m2) and
              salts (fraction of hourly steps in 2020 where RH reaches a perchlorate's
              deliquescence point above its eutectic T; the same salt table as parsers/mcd.py).
              Needs a CDS key (CDS_API_KEY or ~/.cdsapirc) + xarray zarr fsspec; cached per cell
              in data/real/era5/grid_cache.json.
  dust        MERRA-2 DUEXTTAU (550 nm dust AOD), mean of the M2TMNXAER files in data/real/merra2, / --dust-vis-to-ir
  glim        chemistry = mean of Cl, Fe, H2O, K, Si (wt%) and Th (ppm) looked up per GLiM lithology class
              (data/real/glim raster + data/earth_lithology_chemistry.json).  A class-average estimate.
No continuous global Earth source is wired for rocks, bedforms, caves, dust, ice or gullies yet; those columns stay null.

    python tools/build_earth_grid.py --layers permafrost          # local file only
    python tools/build_earth_grid.py --layers power --fetch       # ~one request per land cell
    python tools/build_earth_grid.py --layers era5 --fetch
    python tools/build_earth_grid.py                              # rebuild from caches/local files
Partial runs keep the criteria of layers they did not rebuild (--fresh discards the old file).
"""
from __future__ import annotations

import argparse
import json
import math
import numpy as np
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

CRITERIA_IDS = ["rocks", "chemistry", "topography", "bedforms", "caves", "temperature", "aridity", "dust", "ice", "salts", "periglacial", "gullies",
                # extra scored parts of multi-part criteria (js/criteria.js `key`s)
                "temperature_min", "temperature_range", "salts_ca", "salts_mg", "salts_na"]
ALL_LAYERS = ["power", "permafrost", "era5", "glim", "dust"]
LAYER_CRITERIA = {"power": ["temperature", "topography", "temperature_min", "temperature_range"], "permafrost": ["ice", "periglacial"],
                  "era5": ["aridity", "salts", "salts_ca", "salts_mg", "salts_na"], "glim": ["chemistry"], "dust": ["dust"]}
POWER_DIR = os.path.join(ROOT, "data", "real", "nasa_power", "grid")
ERA5_CACHE = os.path.join(ROOT, "data", "real", "era5", "grid_cache.json")


def log(*a):
    print(*a, flush=True)


# ------------------------------------------------------------------ grid + land mask
def cell_centers(step):
    out = []
    lat = -90 + step / 2
    while lat < 90:
        lon = -180 + step / 2
        while lon < 180:
            out.append((round(lat, 4), round(lon, 4)))
            lon += step
        lat += step
    return out


def land_cells(step):
    """Cell centres on land, using data/earth_coastlines.json (rings are flat [lon, lat, lon, lat, ...])."""
    import numpy as np
    rings = json.load(open(os.path.join(ROOT, "data", "earth_coastlines.json")))["rings"]
    polys = []
    for r in rings:
        a = np.asarray(r, dtype=float).reshape(-1, 2)
        polys.append((a, a[:, 0].min(), a[:, 0].max(), a[:, 1].min(), a[:, 1].max()))
    cells = cell_centers(step)
    q = step / 4
    offs = [(0, 0), (q, q), (q, -q), (-q, q), (-q, -q)]
    px = np.array([[c[1] + dx for dx, dy in offs] for c in cells])
    py = np.array([[min(89.99, max(-89.99, c[0] + dy)) for dx, dy in offs] for c in cells])
    inside = np.zeros(px.shape, dtype=bool)
    for a, x0, x1, y0, y1 in polys:
        m = (px >= x0) & (px <= x1) & (py >= y0) & (py <= y1)
        if not m.any():
            continue
        X, Y = px[m], py[m]
        xs, ys = a[:, 0], a[:, 1]
        xn, yn = np.roll(xs, -1), np.roll(ys, -1)
        hit = np.zeros(X.shape, dtype=bool)
        for x1_, y1_, x2_, y2_ in zip(xs, ys, xn, yn):
            if y1_ == y2_:
                continue
            cond = ((y1_ > Y) != (y2_ > Y)) & (X < (x2_ - x1_) * (Y - y1_) / (y2_ - y1_) + x1_)
            hit ^= cond
        inside[m] ^= hit
    return [c for c, ok in zip(cells, inside.any(axis=1)) if ok]


# -------------------------------------------------------------------------- layers
def layer_power(cells, o):
    from parsers import power as P
    import power_fetch as PF
    os.makedirs(POWER_DIR, exist_ok=True)
    path = lambda c: os.path.join(POWER_DIR, f"{c[0]:g}_{c[1]:g}.json")
    todo = [c for c in cells if not os.path.exists(path(c))]
    if o.fetch and todo:
        log(f"  power: fetching {len(todo)} of {len(cells)} cells ({o.workers} at a time)")
        done = 0

        def one(c):
            try:
                doc = PF.fetch_point(c[0], c[1])
                json.dump(doc, open(path(c), "w"))
                return True
            except Exception as e:     # noqa: BLE001
                log(f"  power: {c} failed: {e}")
                return False
            finally:
                time.sleep(o.delay)
        with ThreadPoolExecutor(o.workers) as ex:
            for ok in ex.map(one, todo):
                done += 1
                if done % 100 == 0 or done == len(todo):
                    log(f"  power: {done}/{len(todo)}")
    out, n = {}, 0
    for c in cells:
        if not os.path.exists(path(c)):
            continue
        try:
            s = P.summarise(json.load(open(path(c))))
        except (OSError, ValueError):
            continue
        t, z = s.get("earth_mean_temperature_k"), s.get("earth_elevation_m")
        tmin, rng = s.get("earth_annual_minimum_k"), s.get("earth_diurnal_range_k")
        # POWER marks missing data with -999 (C); a "temperature" near 0 K is that fill value
        out[c] = {"temperature": t if t and t > 100 else None, "topography": z,
                  "temperature_min": tmin if tmin and tmin > 100 else None,
                  "temperature_range": rng if rng is not None and 0 <= rng < 100 else None}
        n += 1
    if not n:
        raise FileNotFoundError("no POWER cells cached (add --fetch)")
    return out, f"NASA POWER for {n}/{len(cells)} cells"


def layer_permafrost(cells, o):
    from parsers.permafrost import Permafrost
    pf = Permafrost()
    radius = o.step * 111.0 / 2
    out, n = {}, 0
    try:
        for c in cells:
            if c[0] < pf.south:
                continue
            f = pf.mean_fraction(c[0], c[1], radius)
            if f is not None:
                # permafrost area fraction 0-1 -> ice, and also periglacial as a STAND-IN until a real Earth
                # periglacial dataset (pan-Arctic ice-wedge polygons) is wired in; the two then move together.
                out[c] = {"ice": f / 100.0, "periglacial": f / 100.0}
                n += 1
    finally:
        pf.close()
    # Gruber (2012) global index fills every cell the CCI product has no value for (south of 25 N, no-data).
    g_n = 0
    try:
        from parsers.gruber import Gruber
        gz = Gruber()
        for c in cells:
            if c in out:
                continue
            v = gz.mean_index(c[0], c[1], o.step / 2)
            if v is not None:
                out[c] = {"ice": v}
                g_n += 1
    except FileNotFoundError:
        log("  permafrost: Gruber PZI not found in data/real/gruber; cells outside the CCI footprint stay empty")
    return out, f"ESA CCI permafrost for {n} cells (>= {pf.south:g} N) + Gruber PZI for {g_n} more"


def p_water(T):
    """Saturation vapour pressure over liquid water, Pa (Murphy & Koop 2005)."""
    return math.exp(54.842763 - 6763.22 / T - 4.210 * math.log(T) + 0.000367 * T
                    + math.tanh(0.0415 * (T - 218.8)) * (53.878 - 1331.22 / T - 9.44523 * math.log(T) + 0.014025 * T))


def layer_era5(cells, o):
    from parsers import mcd
    cache = {}
    if os.path.exists(ERA5_CACHE):
        cache = json.load(open(ERA5_CACHE))
    key = lambda c: f"{c[0]:g},{c[1]:g}"
    todo = [c for c in cells if len(cache.get(key(c), [])) != 5]
    if o.fetch and todo:
        import era5_arco as E
        ds, _ = E.open_store("surface", "geo")
        ds = ds[["t2m", "d2m"]].sel(time=slice("2020-01-01", "2020-12-31")).isel(time=slice(None, None, o.era5_step))
        os.makedirs(os.path.dirname(ERA5_CACHE), exist_ok=True)
        log(f"  era5: reading {len(todo)} of {len(cells)} cells (resumable; Ctrl-C keeps what is cached)")
        for i, c in enumerate(todo, 1):
            try:
                d = E.select(ds, None, point=(c[0], c[1])).load()
                T, Td = (d[v].values.ravel() for v in ("t2m", "d2m"))
                # The ARCO single-level store has no tcwv, so the water vapour column (kg/m2)
                # is estimated from the 2 m dewpoint with Reitan's (1963) fit:
                # ln W[cm] = 0.1133 + 0.0393 * Td[degC]; 1 cm = 10 kg/m2. A proxy, not a measurement.
                W = 10.0 * np.exp(0.1133 + 0.0393 * (Td - 273.15))
                fl = [mcd.salt_flags(p_water(td) / mcd.p_ice(t), t) for t, td in zip(T, Td)]
                per = [sum(f[n] for f in fl) / len(fl) for n in mcd.SALTS]
                union = sum(any(f.values()) for f in fl) / len(fl)
                cache[key(c)] = [float(W.mean()), union, *per]
            except Exception as e:      # noqa: BLE001
                log(f"  era5: {c} failed: {e}")
            if i % 50 == 0 or i == len(todo):
                json.dump(cache, open(ERA5_CACHE, "w"))
                log(f"  era5: {i}/{len(todo)}")
    keys = list(mcd.SALT_KEYS.values())
    out = {}
    for c in cells:
        e = cache.get(key(c))
        if e and len(e) == 5:           # older 2-value cache entries lack the per-salt fractions: refetch
            out[c] = {"aridity": e[0], "salts": e[1], **dict(zip(keys, e[2:]))}
    if not out:
        raise FileNotFoundError("no ERA5 cells cached (add --fetch; needs a CDS key)")
    return out, f"ERA5 for {len(out)}/{len(cells)} cells"


GLIM_DIR = os.path.join(ROOT, "data", "real", "glim")
GLIM_CODES = {1: "su", 2: "vb", 3: "ss", 4: "pb", 5: "sm", 6: "sc", 7: "va", 8: "mt", 9: "pa", 10: "vi",
              11: "wb", 12: "py", 13: "pi", 14: "ev", 15: "nd", 16: "ig"}      # data/real/glim/Classnames.txt


def layer_glim(cells, o):
    """Chemistry from the GLiM 0.5 deg lithology raster + a class-average chemistry lookup.

    Each 0.5 deg cell holds its dominant GLiM class; classes map onto the Hartmann et al. (2012)
    classes in data/earth_lithology_chemistry.json.  Value = mean of Cl, Fe, H2O, K, Si (wt%) and
    Th (ppm), the same six-element mean the Mars GRS grid uses (cells need all six)."""
    import numpy as np
    path = os.path.join(GLIM_DIR, "glim_wgs84_0point5deg.txt.asc")
    if not os.path.exists(path):
        raise FileNotFoundError(f"{path} (unzip the GLiM 0.5 deg raster from PANGAEA 788537 there)")
    tab = json.load(open(os.path.join(ROOT, "data", "earth_lithology_chemistry.json")))
    m, classes = tab["glim_to_class"], tab["classes"]
    per_code = {}
    for code, glim in GLIM_CODES.items():
        cls = m.get(glim)
        e = classes[cls]["elements"] if cls else None
        vals = [e[k] for k in ("Cl", "Fe", "H2O", "K", "Si", "Th_ppm")] if e else None
        per_code[code] = sum(vals) / 6 if vals and all(v is not None for v in vals) else None
    lut = np.full(17, np.nan)
    for code, v in per_code.items():
        if v is not None:
            lut[code] = v
    with open(path) as f:
        hdr = {k.lower(): float(v) for k, v in (f.readline().split() for _ in range(6))}
        grid = np.loadtxt(f, dtype=int)
    cs = hdr["cellsize"]
    grid = np.where(grid < 1, 0, np.minimum(grid, 16))
    vals = lut[grid]                      # nan = unmapped / water / ice / no data
    out, half = {}, o.step / 2
    for lat, lon in cells:
        r0 = int(round((90 - (lat + half)) / cs)); r1 = int(round((90 - (lat - half)) / cs))
        c0 = int(round(((lon - half) + 180) / cs)); c1 = int(round(((lon + half) + 180) / cs))
        blk = vals[max(r0, 0):r1, max(c0, 0):min(c1, grid.shape[1])]
        ok = blk[~np.isnan(blk)]
        if ok.size >= max(1, blk.size // 5):       # at least a fifth of the sub-cells mapped
            out[(lat, lon)] = {"chemistry": float(ok.mean())}
    return out, f"GLiM lithology chemistry for {len(out)}/{len(cells)} cells"


def layer_dust(cells, o):
    """Earth dust: MERRA-2 dust AOD at 550 nm (DUEXTTAU, M2TMNXAER months in data/real/merra2) x --dust-vis-to-ir.

    Mars dust is the Montabone infrared (9.3 um) column optical depth, which is roughly half the visible
    value, so the Earth visible AOD is divided by --dust-vis-to-ir (default 2.0, an assumption)."""
    from parsers.merra2 import Merra2Dust
    m = Merra2Dust()
    out = {}
    for lat, lon in cells:
        v = m.mean_aod(lat, lon, o.step / 2)
        if v is not None:
            out[(lat, lon)] = {"dust": v / o.dust_vis_to_ir}
    return out, f"MERRA-2 dust for {len(out)}/{len(cells)} cells from {len(m.files)} file(s), visible/IR factor {o.dust_vis_to_ir:g}"


# ---------------------------------------------------------------------------- main
def sig(v, d=5):
    return None if v is None else float(f"{v:.{d}g}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", type=float, default=2.5, help="cell size in degrees (default 2.5)")
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "earth_grid.json"))
    ap.add_argument("--layers", nargs="+", choices=ALL_LAYERS, default=ALL_LAYERS)
    ap.add_argument("--fetch", action="store_true", help="download what the layer needs and is missing")
    ap.add_argument("--fresh", action="store_true", help="ignore the existing output file")
    ap.add_argument("--era5-step", type=int, default=1, help="use every Nth hourly ERA5 step (default 1 = hourly, as the method states)")
    ap.add_argument("--dust-vis-to-ir", type=float, default=2.0, help="divide Earth 550 nm dust AOD by this to approximate Mars-style IR optical depth (default 2.0)")
    ap.add_argument("--workers", type=int, default=4, help="parallel POWER requests")
    ap.add_argument("--delay", type=float, default=0.2, help="seconds each POWER worker waits between requests")
    o = ap.parse_args(argv)

    cells = land_cells(o.step)
    log(f"{len(cells)} land cells at {o.step:g} deg")
    values, built = {c: {} for c in cells}, []
    for name in o.layers:
        t0 = time.time()
        try:
            res, msg = {"power": layer_power, "permafrost": layer_permafrost, "era5": layer_era5, "glim": layer_glim, "dust": layer_dust}[name](cells, o)
        except (FileNotFoundError, OSError, ImportError) as e:
            log(f"[{name}] skipped: {e}")
            continue
        for c, v in res.items():
            values[c].update(v)
        built.append(name)
        log(f"[{name}] {msg} ({time.time() - t0:.1f}s)")

    # keep criteria of layers not rebuilt (and cells already on disk) from the existing file
    produced = {k for n in built for k in LAYER_CRITERIA[n]}
    if os.path.exists(o.out) and not o.fresh:
        try:
            old = json.load(open(o.out))
            if abs((old.get("step_deg") or o.step) - o.step) < 1e-9:
                oc = old["columns"]
                for p in old["points"]:
                    c = (round(p[oc.index("lat")], 4), round(p[oc.index("lon")], 4))
                    if c not in values:
                        continue
                    for k in CRITERIA_IDS:
                        if k not in produced and k in oc and p[oc.index(k)] is not None:
                            values[c].setdefault(k, p[oc.index(k)])
            else:
                log("  existing grid has a different step; not merged")
        except (ValueError, KeyError, OSError):
            pass
    pts = []
    for (lat, lon), v in values.items():
        row = [sig(v.get(k)) for k in CRITERIA_IDS]
        if any(x is not None for x in row):
            pts.append([lat, lon, *row])
    if not pts:
        log("\nNothing was built and there is no earlier grid to keep; not writing an empty file.")
        return
    os.makedirs(os.path.dirname(o.out), exist_ok=True)
    json.dump({"note": "Real Earth data sampled per land cell by tools/build_earth_grid.py; null = no source/data, skipped by the scorer.",
               "step_deg": o.step, "columns": ["lat", "lon", *CRITERIA_IDS], "points": pts},
              open(o.out, "w"), separators=(",", ":"))
    log(f"\nWrote {len(pts)} cells -> {o.out}")
    for i, k in enumerate(CRITERIA_IDS):
        n = sum(1 for p in pts if p[2 + i] is not None)
        log(f"  {k:12s} {n:5d} / {len(pts)}")


if __name__ == "__main__":
    main()
