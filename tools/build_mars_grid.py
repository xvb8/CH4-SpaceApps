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

    # download what is missing, only for one region, deleting raw data as it goes
    python tools/build_mars_grid.py --fetch --free-raw --bbox -10 30 60 100

Layers (each fills the raw columns the existing parsers use, then
parsers.criteria.to_criteria turns them into criterion values, exactly like
the anchor-region pipeline):

    grs      Odyssey GRS 5x5 maps        -> chemistry (Cl, Fe, H2O, K, Si, Th), ice
    caves    MGC3 cave candidates        -> caves
    gullies  Noblet gullied hillslopes   -> periglacial, gullies (only inside the mapped bands)
    mola     MOLA MEGDR topography       -> topography   (needs the .lbl/.img tiles)
    mcs      MCS DDR surface temperature -> temperature  (needs the DDR .TAB + .FMT)
    tes      TES mineral maps (ASU VICAR)  -> rocks (basaltic, carbonate, sulfate, silica; needs
                                              tools/tes_asu_fetch.py --rocks)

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
CRITERIA_IDS = ["rocks", "chemistry", "topography", "bedforms", "caves", "temperature", "aridity", "dust", "ice", "salts", "periglacial", "gullies",
                # extra scored parts of multi-part criteria (js/criteria.js `key`s)
                "temperature_min", "temperature_range", "salts_ca", "salts_mg", "salts_na",
                "rocks_basaltic", "rocks_carbonate", "rocks_sulfate", "rocks_silica"]
CHEM_ELEMENTS = ["cl", "fe", "h2o", "k", "si", "th"]
ALL_LAYERS = ["grs", "caves", "gullies", "mola", "mcs", "mcd", "dust", "tes"]
# which UI criteria each layer produces (used to keep the others when only some layers are rebuilt)
LAYER_CRITERIA = {"grs": ["chemistry", "ice"], "caves": ["caves"], "gullies": ["periglacial", "gullies"],
                  "mola": ["topography"], "mcs": ["temperature"], "mcd": ["aridity", "salts", "salts_ca", "salts_mg", "salts_na", "temperature_min", "temperature_range"], "dust": ["dust"],
                  "tes": ["rocks", "rocks_basaltic", "rocks_carbonate", "rocks_sulfate", "rocks_silica"]}
REGIONAL_LAYERS = {"mola", "mcs"}  # layers that --bbox restricts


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
def layer_grs(raw, step, nlat, nlon, o):
    from parsers.grs import GRS
    g = GRS()
    for idx in range(len(raw)):
        lat, lon = cell_center(idx, step, nlon)
        raw[idx].update(g.query(lat, lon))
    return f"GRS from {os.path.relpath(g.folder, ROOT)} ({', '.join(sorted(g.grids))})"


def layer_caves(raw, step, nlat, nlon, o):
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


def layer_gullies(raw, step, nlat, nlon, o):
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


def tools_module(name):
    """Import a script from tools/ (a folder of scripts, not a package)."""
    tools = os.path.join(ROOT, "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    return __import__(name)


def in_bbox(lat, lon, bbox):
    """bbox = (min_lat, max_lat, west_lon, east_lon) in degrees east; None means everywhere."""
    if bbox is None:
        return True
    lo, hi, w, e = bbox
    if not lo <= lat <= hi:
        return False
    lon, w, e = lon % 360.0, w % 360.0, e % 360.0
    return w <= lon <= e if w <= e else (lon >= w or lon <= e)


def layer_mola(raw, step, nlat, nlon, o):
    """Topography: group cells by the MEG128 tile that covers them, then load one tile at a
    time (downloading it first if --fetch), so at most one 130 MB tile is on disk at once
    when --free-raw is set. Only tiles under the requested region are ever touched."""
    mf = tools_module("mola_fetch")
    from parsers.mola import DEFAULT_FOLDER, Tile
    groups = {}
    for idx in range(len(raw)):
        lat, lon = cell_center(idx, step, nlon)
        if abs(lat) > 88 or not in_bbox(lat, lon, o.bbox):  # MEG128 stops at +-88 deg
            continue
        groups.setdefault(mf.tile_for(lat, lon), []).append(idx)
    if not groups:
        raise FileNotFoundError("no grid cells in the requested region")
    names = ", ".join(f"{a}/{b}" for a, b in sorted(groups))
    log(f"  mola: {len(groups)} tile(s) cover the region: {names}")
    offs = (-step / 3, 0.0, step / 3)  # 3x3 sub-samples: one 463 m pixel is not a 148 km cell
    done, missing = 0, []
    for key, idxs in sorted(groups.items()):
        lbl = os.path.join(DEFAULT_FOLDER, mf.tile_name("t", *key, "lbl"))
        img = os.path.join(DEFAULT_FOLDER, mf.tile_name("t", *key, "img"))
        fetched = False
        if not (os.path.exists(lbl) and os.path.exists(img)):
            if not o.fetch:
                missing.append(mf.tile_name("t", *key, "img"))
                continue
            lat0, lon0 = cell_center(idxs[0], step, nlon)
            if mf.fetch_tile(lat0, lon0, DEFAULT_FOLDER, "t") is None:
                missing.append(mf.tile_name("t", *key, "img") + " (download failed)")
                continue
            fetched = True
        tile = Tile(lbl)
        if not tile.img:
            missing.append(os.path.basename(lbl) + " (no matching .img)")
            continue
        for idx in idxs:
            lat, lon = cell_center(idx, step, nlon)
            vals = [tile.value(max(-90.0, min(90.0, lat + dy)), lon + dx)
                    for dy in offs for dx in offs
                    if tile.contains(max(-90.0, min(90.0, lat + dy)), lon + dx)]
            if vals:
                raw[idx]["mola_elevation_m"] = sum(vals) / len(vals)
        done += 1
        log(f"  mola: tile {key[0]}/{key[1]} done ({len(idxs)} cells)")
        if fetched and o.free_raw:
            os.remove(tile.img)
            log(f"  mola: removed {os.path.basename(tile.img)} (--free-raw)")
    if missing:
        log("  mola: tiles not on disk: " + ", ".join(missing) + ("" if o.fetch else "  (add --fetch to download them)"))
    if not done:
        raise FileNotFoundError("no MOLA TOPOGRAPHY tiles available")
    return f"MOLA from {done}/{len(groups)} tiles"


def save_mcs_cache(path, bin_deg, quality, agg, seen, n_prof):
    import json
    with open(path, "w") as f:
        json.dump({"bin_deg": bin_deg, "quality": quality, "profiles": n_prof, "tables": sorted(seen),
                   "bins": {str(k): v for k, v in agg.items()}}, f, separators=(",", ":"))


def layer_mcs(raw, step, nlat, nlon, o):
    """Surface temperature. MCS tables are indexed by time, not place, so the downloader
    samples days across a Mars year (every season, all six 4-hour tables of each day) and each
    day is reduced to per-bin statistics and then deleted (--free-raw). Profiles are binned at
    --mcs-bin-deg (>= the grid step) because one day only crosses a bin a few times, then every
    grid cell takes its bin's value. Note MCS is sun-synchronous (~3 am / 3 pm), so the mean is
    the mean of those two local times, not a 24-hour mean."""
    from parsers import mcs as M
    import json
    folder = M.DEFAULT_FOLDER
    bin_deg = max(step, o.mcs_bin_deg)
    b_lat, b_lon = axes(bin_deg)
    # Per-bin statistics accumulate in a cache across runs, so fetching more days adds to the
    # temperature instead of replacing it, and a default build reuses what was already fetched.
    cache_path = os.path.join(ROOT, "data", "mcs_bins.json")
    agg, seen, missing, n_prof = {}, set(), [], 0
    had_cache = False
    if os.path.exists(cache_path) and not o.fresh:
        try:
            c = json.load(open(cache_path))
            if c.get("bin_deg") == bin_deg and c.get("quality") == o.mcs_quality:
                agg = {int(k): v for k, v in c["bins"].items()}
                seen, n_prof, had_cache = set(c["tables"]), c["profiles"], True
            else:
                log(f"  mcs: cache was built with bin={c.get('bin_deg')} quality={c.get('quality')}; "
                    f"starting a new one for bin={bin_deg:g} quality={o.mcs_quality}")
        except (ValueError, KeyError):
            pass
    explicit = "mcs" in (o.layers_given or [])
    if not had_cache and not o.fetch and not explicit:
        raise FileNotFoundError("no MCS cache yet (data/mcs_bins.json); keeping existing temperature. "
                                "Run once with --layers mcs --fetch to build it")

    def take(lbl):
        nonlocal n_prof
        key = os.path.basename(lbl)
        if key in seen:
            return
        seen.add(key)
        for lat, lon, t in M.iter_profiles(lbl, [folder], missing, o.mcs_quality):
            a = agg.setdefault(cell_index(lat, lon, bin_deg, b_lat, b_lon), [0, 0.0, t, t])
            a[0] += 1
            a[1] += t
            a[2] = min(a[2], t)
            a[3] = max(a[3], t)
            n_prof += 1

    for lbl in M.find_labels([folder]):
        take(lbl)
    if o.fetch:
        mf = tools_module("mcs_fetch")
        days = ([__import__("datetime").date.fromisoformat(d) for d in o.mcs_dates]
                if o.mcs_dates else mf.sample_dates(o.mcs_my, o.mcs_samples))
        todo = [d for d in days if not any(f"{d:%Y%m%d}{h:02d}_DDR.LBL" in seen for h in mf.HOURS)]
        log(f"  mcs: {len(days) - len(todo)} day(s) already in the cache; fetching {len(todo)} "
            f"(~{len(todo) * 36} MB, {'each deleted after use' if o.free_raw else 'kept on disk'})")
        for day in todo:
            for lbl in mf.fetch_day(day, folder):
                take(str(lbl))
            if o.free_raw:
                mf.remove_day(day, folder)
            log(f"  mcs: {day} done, {n_prof} profiles so far")
            save_mcs_cache(cache_path, bin_deg, o.mcs_quality, agg, seen, n_prof)
    if n_prof:
        save_mcs_cache(cache_path, bin_deg, o.mcs_quality, agg, seen, n_prof)
    for name, why in missing[:3]:
        log(f"  mcs: skipped {name}: missing {', '.join(why)}")
    if len(missing) > 3:
        log(f"  mcs: ... and {len(missing) - 3} more tables with the same problem")
    if not n_prof:
        raise FileNotFoundError("no usable MCS profiles (add --fetch to download days; "
                                "the .FMT structure file must also be available)")
    used = 0
    for idx in range(len(raw)):
        lat, lon = cell_center(idx, step, nlon)
        if not in_bbox(lat, lon, o.bbox):
            continue
        a = agg.get(cell_index(lat, lon, bin_deg, b_lat, b_lon))
        if a and a[0] >= o.min_profiles:
            raw[idx].update(mcs_surface_temp_k_mean=a[1] / a[0], mcs_surface_temp_k_min=a[2],
                            mcs_surface_temp_k_max=a[3], mcs_profiles=a[0])
            used += 1
    return (f"MCS: {n_prof} profiles in {len(agg)} {bin_deg:g} deg bins, "
            f"{used} cells with >= {o.min_profiles} profiles")


def layer_mcd(raw, step, nlat, nlon, o):
    """Aridity (water-vapour column) and salt deliquescence from Mars Climate Database snapshots in
    data/real/mcd (fetch them with tools/mcd_snapshots.py). The MCD grid is coarse, so each cell takes
    the nearest MCD point's value."""
    from parsers import mcd as M
    m = M.MCD()
    if not m.used:
        raise FileNotFoundError("no MCD snapshots in data/real/mcd (run tools/mcd_snapshots.py)")
    if m.unknown:
        log("  mcd: ignored columns: " + ", ".join(sorted(m.unknown)))
    n = 0
    for idx in range(len(raw)):
        lat, lon = cell_center(idx, step, nlon)
        v = m.at(lat, lon)
        if v:
            for k, val in v.items():
                if val is not None:
                    raw[idx]["mcd_" + k] = val
            n += 1
    return f"MCD from {m.used} snapshot(s), {n} cells"


def layer_dust(raw, step, nlat, nlon, o):
    """Mean column dust optical depth from the Montabone climatology in data/real/montabone."""
    from parsers.montabone import Montabone
    m = Montabone()
    n = 0
    for idx in range(len(raw)):
        lat, lon = cell_center(idx, step, nlon)
        v = m.at(lat, lon)
        if v is not None:
            raw[idx]["dust_cdod"] = v
            n += 1
    return f"Montabone dust from {len(m.files)} file(s), {n} cells"


def layer_tes(raw, step, nlat, nlon, o):
    """Rocks and minerals from the TES mineral maps in data/real/tes (tools/tes_asu_fetch.py --rocks).
    A cell takes the mean of the valid pixels inside it and needs --tes-min-valid of them; cells
    beyond --tes-lat-max stay null because TES coverage thins toward the poles."""
    from parsers.tes import TES
    t = TES()
    for why in t.problems:
        log(f"  tes: skipped {why}")
    if not t.classes:
        raise FileNotFoundError("no complete TES mineral maps in data/real/tes (run tools/tes_asu_fetch.py --rocks)")
    n = 0
    for idx in range(len(raw)):
        lat, lon = cell_center(idx, step, nlon)
        if abs(lat) > o.tes_lat_max:
            continue
        v = t.cell(lat, lon, step, o.tes_min_valid)
        if v:
            for k, val in v.items():
                raw[idx]["tes_" + k] = val
            n += 1
    return (f"TES classes {', '.join(t.classes)} ({len(t.maps)} maps), {n} cells with data "
            f"(|lat| <= {o.tes_lat_max:g}, >= {o.tes_min_valid:.0%} valid pixels)")


# ------------------------------------------------------- row -> UI criterion value
def ui_values(row):
    """Raw parser columns -> one value per UI criterion (mirrors tools/csv_to_ui_json.mjs)."""
    from parsers.criteria import to_criteria
    c = to_criteria(row)
    chem = [c.get(f"chemical_composition_{e}") for e in CHEM_ELEMENTS]
    # geology is the mean of the six elements, so it is only comparable between cells
    # where all six exist; a mean of whatever subset is present is a different quantity.
    geology = sum(chem) / len(chem) if all(v is not None for v in chem) else None
    # Rocks: the four TES classes are scored one at a time; the display value is their total, which
    # is only comparable between cells where all four exist (like chemistry).
    classes = [row.get("tes_" + k) for k in ("basaltic", "carbonate", "sulfate", "silica")]
    tube = c.get("cave_tube_diameter")
    caves = tube if tube is not None else c.get("cave_skylight_pit")
    return {
        "rocks": sum(classes) if all(v is not None for v in classes) else None,
        "rocks_basaltic": row.get("tes_basaltic"),
        "rocks_carbonate": row.get("tes_carbonate"),
        "rocks_sulfate": row.get("tes_sulfate"),
        "rocks_silica": row.get("tes_silica"),
        "chemistry": geology,
        "bedforms": None,  # no Mars bedform dataset loaded yet
        "topography": c.get("elevation"),
        "caves": caves,
        "temperature": c.get("mean_temperature_k"),
        "aridity": row.get("mcd_aridity"),
        "dust": row.get("dust_cdod"),
        "temperature_min": row.get("mcd_temperature_min"),
        "temperature_range": row.get("mcd_temperature_range"),
        "salts_ca": row.get("mcd_salts_ca"),
        "salts_mg": row.get("mcd_salts_mg"),
        "salts_na": row.get("mcd_salts_na"),
        "ice": c.get("ice_consistency"),
        "salts": row.get("mcd_salts"),
        "periglacial": c.get("periglacial_landform_area"),
        "gullies": c.get("gully_presence"),
    }


def old_value(old, idx, criterion):
    """A criterion's value from an existing grid file, looked up by column name (older files
    may lack newer columns, which then read as missing)."""
    cols = old.get("columns", [])
    if criterion not in cols and criterion == "chemistry" and "geology" in cols:
        criterion = "geology"          # the column was called geology before the 11-criteria split
    return old["points"][idx][cols.index(criterion)] if criterion in cols else None


def sig(v, digits=5):
    return None if v is None else float(f"{v:.{digits}g}")


# ------------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", type=float, default=2.5, help="cell size in degrees (default 2.5)")
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "mars_grid.json"))
    ap.add_argument("--layers", nargs="+", choices=ALL_LAYERS, default=ALL_LAYERS)
    ap.add_argument("--min-profiles", type=int, default=3,
                    help="MCS: minimum profiles in a bin before its temperature is used (default 3)")
    ap.add_argument("--fetch", action="store_true",
                    help="download missing MOLA tiles / MCS days (only the ones the region needs)")
    ap.add_argument("--free-raw", action="store_true",
                    help="with --fetch, delete each downloaded tile/day after it has been reduced")
    ap.add_argument("--bbox", type=float, nargs=4, metavar=("MINLAT", "MAXLAT", "WLON", "ELON"),
                    help="limit MOLA and MCS to this region (degrees east), e.g. --bbox -10 30 60 100")
    ap.add_argument("--fresh", action="store_true",
                    help="ignore the existing output file instead of keeping criteria this run did not rebuild")
    ap.add_argument("--tes-lat-max", type=float, default=60.0,
                    help="TES rocks: leave cells poleward of this latitude empty (default 60)")
    ap.add_argument("--tes-min-valid", type=float, default=0.5,
                    help="TES rocks: share of a cell's pixels that must have data (default 0.5)")
    ap.add_argument("--mcs-my", type=int, default=33, help="Mars year to sample for MCS (default 33)")
    ap.add_argument("--mcs-samples", type=int, default=24, help="MCS days to sample through that year (default 24)")
    ap.add_argument("--mcs-dates", nargs="+", metavar="YYYY-MM-DD",
                    help="fetch these specific MCS days instead of sampling a Mars year")
    ap.add_argument("--mcs-bin-deg", type=float, default=5.0,
                    help="MCS: bin size in degrees, at least the grid step (default 5)")
    ap.add_argument("--mcs-quality", choices=sorted(__import__("parsers.mcs", fromlist=["x"]).QUALITY_RULES),
                    default="standard",
                    help="MCS retrieval-quality filter: standard (default), strict (surface views within 30 deg "
                         "of nadir only) or off")
    args = ap.parse_args(argv)
    args.layers_given = [l for l in (argv if argv is not None else sys.argv[1:]) if l in ALL_LAYERS] \
        if any(a == "--layers" for a in (argv if argv is not None else sys.argv[1:])) else None
    args.bbox = tuple(args.bbox) if args.bbox else None

    nlat, nlon = axes(args.step)
    raw = [{} for _ in range(nlat * nlon)]
    built, skipped = [], []
    for name in args.layers:
        t0 = time.time()
        try:
            fn = {"grs": layer_grs, "caves": layer_caves, "gullies": layer_gullies,
                  "mola": layer_mola, "mcs": layer_mcs, "mcd": layer_mcd, "dust": layer_dust, "tes": layer_tes}[name]
            msg = fn(raw, args.step, nlat, nlon, args)
            built.append(name)
            log(f"[{name}] {msg} ({time.time() - t0:.1f}s)")
        except (FileNotFoundError, OSError) as e:
            skipped.append(name)
            log(f"[{name}] skipped: {e}")

    # A partial run must not wipe the grid: criteria whose layer was not built this run are
    # carried over from the existing file, and with --bbox so are cells outside the region.
    old = None
    if not args.fresh and os.path.exists(args.out):
        try:
            with open(args.out) as f:
                o = json.load(f)
            if o.get("step_deg") == args.step and len(o.get("points", [])) == nlat * nlon:
                old = o
        except (ValueError, OSError):
            old = None
    produced = {k for name in built for k in LAYER_CRITERIA[name]}
    regional = {k for name in built if name in REGIONAL_LAYERS for k in LAYER_CRITERIA[name]}
    carried = sorted(set(CRITERIA_IDS) - produced) if old else []
    if carried:
        log(f"Kept existing values for: {', '.join(carried)} (layers not built this run; use --fresh to discard)")
    if old and args.bbox and regional:
        log(f"Kept existing values outside the bbox for: {', '.join(sorted(regional))}")

    points, filled = [], {k: 0 for k in CRITERIA_IDS}
    for idx, row in enumerate(raw):
        vals = ui_values(row)
        lat, lon = cell_center(idx, args.step, nlon)
        merged = [sig(vals[k]) for k in CRITERIA_IDS]
        if old:
            for j, k in enumerate(CRITERIA_IDS):
                if k not in produced or (k in regional and args.bbox and not in_bbox(lat, lon, args.bbox)):
                    merged[j] = old_value(old, idx, k)
        for j, k in enumerate(CRITERIA_IDS):
            filled[k] += merged[j] is not None
        points.append([lat, lon] + merged)

    out = {
        "note": "Real data sampled on a regular Mars grid by tools/build_mars_grid.py. "
                "Criterion values are raw measurements in each criterion's own unit "
                "(see js/criteria.js). null = no data for that cell.",
        "step_deg": args.step,
        "nlat": nlat,
        "nlon": nlon,
        "layers": sorted(set(old.get("layers", [])) | set(built)) if old else built,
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
