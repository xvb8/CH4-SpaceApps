#!/usr/bin/env python3
"""Build data/mars_grid.json: a dense, global Mars grid of the UI criteria.

Why: the site used to describe Mars with 19 named anchor regions and blend the
nearest four for any other point, so most of a click's criteria were either
borrowed from far away or n/a. The datasets (Odyssey GRS, MOLA, MCS, MGC3,
Noblet gullies, ...) are continuous, so this script samples them on a regular
lat/lon grid and the site reads the cell containing the clicked point.

It uses whatever raw data exists under data/real/ (and grs_data/) and skips
layers whose files are missing, so the same command works on a machine with
only the committed data and on one with the full downloads:

    python tools/build_mars_grid.py                      # 2.5 deg, all layers
    python tools/build_mars_grid.py --step 5 --layers grs caves gullies
    python tools/build_mars_grid.py --min-profiles 5     # stricter MCS cells

Layers (each fills the raw columns the existing parsers use, then
parsers.criteria.to_criteria turns them into criterion values, exactly like
the anchor-region pipeline):

    grs      Odyssey GRS 5x5 maps        -> geology (Cl, Fe, H2O, K, Si, Th), ice
    caves    MGC3 cave candidates        -> caves
    gullies  Noblet gullied hillslopes   -> periglacial (only inside the mapped bands)
    mola     MOLA MEGDR topography       -> topography   (needs the .lbl/.img tiles)
    mcs      MCS DDR surface temperature -> temperature  (needs the DDR .TAB + .FMT)

Output (data/mars_grid.json): row-major cells, south to north then west to east,
so the cell holding (lat, lon) is index  row * nlon + col  with
row = floor((lat + 90) / step), col = floor((lon + 180) / step). Missing values
are null (never 0), and the scorer skips them.
"""

import argparse
import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from parsers.geo import lon_180  # noqa: E402

MARS_RADIUS_KM = 3389.5
CRITERIA_IDS = ["geology", "topography", "caves", "temperature", "ice", "periglacial"]
CHEM_ELEMENTS = ["cl", "fe", "h2o", "k", "si", "th"]
ALL_LAYERS = ["grs", "caves", "gullies", "mola", "mcs"]


# ---------------------------------------------------------------- grid helpers
def axes(step):
    nlat, nlon = 180 / step, 360 / step
    if abs(nlat - round(nlat)) > 1e-9 or abs(nlon - round(nlon)) > 1e-9:
        raise SystemExit(f"--step {step} must divide 180 and 360 evenly (e.g. 1, 2, 2.5, 5)")
    return int(round(nlat)), int(round(nlon))


def cell_index(lat, lon, step, nlat, nlon):
    row = min(nlat - 1, max(0, int(math.floor((lat + 90.0) / step))))
    col = min(nlon - 1, max(0, int(math.floor((lon_180(lon) + 180.0) / step))))
    return row * nlon + col


def cell_center(idx, step, nlon):
    row, col = divmod(idx, nlon)
    return -90.0 + (row + 0.5) * step, -180.0 + (col + 0.5) * step


def cell_area_km2(lat_center, step):
    """Spherical area of one cell (a lat/lon rectangle) in km^2."""
    lo, hi = math.radians(lat_center - step / 2), math.radians(lat_center + step / 2)
    return MARS_RADIUS_KM ** 2 * math.radians(step) * (math.sin(hi) - math.sin(lo))


def log(msg):
    print(msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------- layers
def layer_grs(raw, step, nlat, nlon):
    from parsers.grs import GRS
    g = GRS()
    for idx in range(len(raw)):
        lat, lon = cell_center(idx, step, nlon)
        raw[idx].update(g.query(lat, lon))
    return f"GRS from {os.path.relpath(g.folder, ROOT)} ({', '.join(sorted(g.grids))})"


def layer_caves(raw, step, nlat, nlon):
    from parsers.caves import Caves
    pts = Caves().points  # (lat, lon, diameter_m, type, depth_m, priority)
    count, widest = {}, {}
    for lat, lon, dia, *_ in pts:
        i = cell_index(lat, lon, step, nlat, nlon)
        count[i] = count.get(i, 0) + 1
        if dia is not None and dia > 0:
            widest[i] = max(widest.get(i, 0.0), dia)
    for idx in range(len(raw)):
        raw[idx]["cave_skylight_pit"] = 1 if idx in count else 0
        raw[idx]["cave_max_diameter_m"] = widest.get(idx)
    return f"MGC3 caves: {len(pts)} candidates in {len(count)} cells"


def layer_gullies(raw, step, nlat, nlon):
    from parsers.gullies import MAPPED_BANDS, SHAPES_FILE, read_polygon_areas
    if not os.path.exists(SHAPES_FILE):
        raise FileNotFoundError(SHAPES_FILE)
    polys = read_polygon_areas(SHAPES_FILE)  # (centre_lat, centre_lon, area_km2)
    area, n = {}, {}
    for lat, lon, a in polys:
        i = cell_index(lat, lon, step, nlat, nlon)
        area[i] = area.get(i, 0.0) + a
        n[i] = n.get(i, 0) + 1
    for idx in range(len(raw)):
        lat, _ = cell_center(idx, step, nlon)
        if not any(lo <= lat <= hi for lo, hi in MAPPED_BANDS):
            continue  # gullies were not mapped here: stay null, not 0
        raw[idx]["periglacial_landform_area"] = min(1.0, area.get(idx, 0.0) / cell_area_km2(lat, step))
        raw[idx]["gully_presence"] = 1 if idx in n else 0
    return f"Noblet gullies: {len(polys)} hillslopes in {len(n)} cells"


def layer_mola(raw, step, nlat, nlon):
    from parsers.mola import MOLA
    m = MOLA()
    if not any(t.output == "mola_elevation_m" for t in m.tiles):
        raise FileNotFoundError("no MOLA TOPOGRAPHY .lbl/.img tiles in data/real/mars_mola_megdr")
    # Mean of a 3x3 sub-sample per cell: one 463 m pixel is not representative of a 148 km cell.
    offs = (-step / 3, 0.0, step / 3)
    t0 = time.time()
    for idx in range(len(raw)):
        lat, lon = cell_center(idx, step, nlon)
        vals = []
        for dy in offs:
            for dx in offs:
                v = m.query(max(-90.0, min(90.0, lat + dy)), lon + dx).get("mola_elevation_m")
                if v is not None:
                    vals.append(v)
        if vals:
            raw[idx]["mola_elevation_m"] = sum(vals) / len(vals)
        if idx and idx % 2000 == 0:
            log(f"  mola {idx}/{len(raw)} cells ({time.time() - t0:.0f}s)")
    return f"MOLA from {len(m.tiles)} tiles"


def layer_mcs(raw, step, nlat, nlon, min_profiles):
    from parsers.mcs import MCS
    m = MCS()
    for name, why in m.missing:
        log(f"  mcs: skipped {name}: missing {', '.join(why)}")
    if not m.profiles:
        raise FileNotFoundError("no usable MCS DDR profiles (need the .TAB and the .FMT structure files)")
    agg = {}
    for lat, lon, t in m.profiles:
        a = agg.setdefault(cell_index(lat, lon, step, nlat, nlon), [0, 0.0, t, t])
        a[0] += 1
        a[1] += t
        a[2] = min(a[2], t)
        a[3] = max(a[3], t)
    used = 0
    for idx, (n, total, tmin, tmax) in agg.items():
        if n >= min_profiles:
            raw[idx].update(mcs_surface_temp_k_mean=total / n, mcs_surface_temp_k_min=tmin,
                            mcs_surface_temp_k_max=tmax, mcs_profiles=n)
            used += 1
    return f"MCS: {len(m.profiles)} profiles, {used} cells with >= {min_profiles} profiles"


# ------------------------------------------------------- row -> UI criterion value
def ui_values(row):
    """Raw parser columns -> one value per UI criterion (mirrors tools/csv_to_ui_json.mjs)."""
    from parsers.criteria import to_criteria
    c = to_criteria(row)
    chem = [c.get(f"chemical_composition_{e}") for e in CHEM_ELEMENTS]
    # geology is the mean of the six elements, so it is only comparable between cells
    # where all six exist; a mean of whatever subset is present is a different quantity.
    geology = sum(chem) / len(chem) if all(v is not None for v in chem) else None
    tube = c.get("cave_tube_diameter")
    caves = tube if tube is not None else c.get("cave_skylight_pit")
    return {
        "geology": geology,
        "topography": c.get("elevation"),
        "caves": caves,
        "temperature": c.get("mean_temperature_k"),
        "ice": c.get("ice_consistency"),
        "periglacial": c.get("periglacial_landform_area"),
    }


def sig(v, digits=5):
    return None if v is None else float(f"{v:.{digits}g}")


# ------------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", type=float, default=2.5, help="cell size in degrees (default 2.5)")
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "mars_grid.json"))
    ap.add_argument("--layers", nargs="+", choices=ALL_LAYERS, default=ALL_LAYERS)
    ap.add_argument("--min-profiles", type=int, default=3,
                    help="MCS: minimum profiles in a cell before its temperature is used (default 3)")
    args = ap.parse_args(argv)

    nlat, nlon = axes(args.step)
    raw = [{} for _ in range(nlat * nlon)]
    built, skipped = [], []
    for name in args.layers:
        t0 = time.time()
        try:
            fn = {"grs": layer_grs, "caves": layer_caves, "gullies": layer_gullies,
                  "mola": layer_mola, "mcs": lambda *a: layer_mcs(*a, args.min_profiles)}[name]
            msg = fn(raw, args.step, nlat, nlon)
            built.append(name)
            log(f"[{name}] {msg} ({time.time() - t0:.1f}s)")
        except (FileNotFoundError, OSError) as e:
            skipped.append(name)
            log(f"[{name}] skipped: {e}")

    points, filled = [], {k: 0 for k in CRITERIA_IDS}
    for idx, row in enumerate(raw):
        vals = ui_values(row)
        lat, lon = cell_center(idx, args.step, nlon)
        for k in CRITERIA_IDS:
            filled[k] += vals[k] is not None
        points.append([lat, lon] + [sig(vals[k]) for k in CRITERIA_IDS])

    out = {
        "note": "Real data sampled on a regular Mars grid by tools/build_mars_grid.py. "
                "Criterion values are raw measurements in each criterion's own unit "
                "(see js/criteria.js). null = no data for that cell.",
        "step_deg": args.step,
        "nlat": nlat,
        "nlon": nlon,
        "layers": built,
        "layers_skipped": skipped,
        "populated_cells": filled,
        "columns": ["lat", "lon"] + CRITERIA_IDS,
        "points": points,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    total = len(points)
    log(f"\nWrote {total} cells ({nlat} x {nlon} at {args.step} deg) -> {args.out} "
        f"({os.path.getsize(args.out) / 1024:.0f} KB)")
    for k in CRITERIA_IDS:
        log(f"  {k:12} {filled[k]:6d} / {total}  ({100 * filled[k] / total:5.1f}%)")
    if skipped:
        log(f"Skipped layers (no data found): {', '.join(skipped)}")
    return out


if __name__ == "__main__":
    main()
