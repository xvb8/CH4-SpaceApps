"""Mars Climate Sounder (MCS) DDR temperature at any location.

Built from the DDR label given (2025070100_DDR.LBL, MRO-M-MCS-5-DDR-V6.2):
  ^TABLE = (<name>.TAB, <start byte>), ASCII, ROWS, ROW_BYTES,
  ^STRUCTURE = MCS_DDR1.FMT for the per-profile columns (lat, lon, surface T, ...).

Column positions come from MCS_DDR1.FMT (OBJECT = COLUMN with NAME / START_BYTE /
BYTES), not hard-coded, so this works for any DDR version. Until the .TAB and the
.FMT files are in the folder, query() returns None for every output (skipped).

Outputs per location (profiles whose lat/lon fall within radius_km):
  mcs_surface_temp_k_mean, mcs_surface_temp_k_min, mcs_surface_temp_k_max, mcs_profiles
These feed mean_temperature_k / annual_minimum_k / diurnal_range_k once
enough files (seasons, local times) are present.
"""

import glob
import os
import re

from parsers.geo import DATA_ROOT, bbox_deg, within

DEFAULT_FOLDER = os.path.join(DATA_ROOT, "pds_mcs")
# Column names to look for in MCS_DDR1.FMT (first match wins, case-insensitive)
LAT_NAMES = ("PROFILE_LAT",)
LON_NAMES = ("PROFILE_LON",)
TSURF_NAMES = ("T_SURF", "TSURF", "SURF_T", "T_SURFACE", "SURFACE_TEMPERATURE")
# If none of the exact names is in the .FMT, accept a column that looks like surface
# temperature (T_SURF, TSURF, SURF_TEMP, SURFACE_T, ...) but not its error or quality flag.
_TSURF_LIKE = re.compile(r"^(T_?SURF|SURF(ACE)?_?T(EMP(ERATURE)?)?)(?!.*(ERR|QUAL|FLAG))")
NODATA_AT_OR_BELOW = -9999.0
OUTPUTS = ("mcs_surface_temp_k_mean", "mcs_surface_temp_k_min", "mcs_surface_temp_k_max", "mcs_profiles")


def _find(folder, name):
    hits = [p for p in os.listdir(folder) if p.lower() == name.lower()]
    return os.path.join(folder, hits[0]) if hits else None


def parse_label(path):
    """TABLE pointer, start byte, rows, row bytes and structure file of a DDR label."""
    text = open(path, errors="replace").read()
    m = re.search(r'\^TABLE\s*=\s*\(\s*"([^"]+)"\s*,\s*(\d+)', text)
    get = lambda key: (re.search(r"\b%s\s*=\s*(\S+)" % key, text) or [None, None])[1]
    struct = re.search(r'\^STRUCTURE\s*=\s*"([^"]+)"', text)
    return {
        "table": m.group(1) if m else None,
        "start_byte": int(m.group(2)) if m else 1,
        "rows": int(get("ROWS")) if get("ROWS") else None,
        "row_bytes": int(get("ROW_BYTES")) if get("ROW_BYTES") else None,
        "structure": struct.group(1) if struct else "MCS_DDR1.FMT",
    }


def parse_fmt(path):
    """{COLUMN NAME: (start_byte 1-based, bytes)} from a PDS3 .FMT file."""
    cols, cur = {}, {}
    for line in open(path, errors="replace"):
        line = line.strip()
        if line.startswith("OBJECT") and "COLUMN" in line:
            cur = {}
        elif line.startswith("END_OBJECT"):  # checked before "=": "END_OBJECT = COLUMN"
            if cur.get("NAME") and "START_BYTE" in cur and "BYTES" in cur:
                cols[cur["NAME"].upper()] = (int(cur["START_BYTE"]), int(cur["BYTES"]))
            cur = {}
        elif "=" in line:
            k, v = [x.strip() for x in line.split("=", 1)]
            cur[k] = v.strip('"')
    return cols


def _pick(cols, names, like=None):
    for n in names:
        if n in cols:
            return cols[n]
    if like is not None:
        for n, pos in cols.items():
            if like.match(n) and not any(w in n for w in ("ERR", "QUAL", "FLAG")):
                return pos
    return None


def _field(line, pos):
    start, size = pos
    try:
        v = float(line[start - 1:start - 1 + size].strip().strip('"'))
    except ValueError:
        return None
    return None if v <= NODATA_AT_OR_BELOW else v


def find_labels(folders):
    """All DDR labels under the given folders (the archive nests them in subfolders)."""
    labels = []
    for f in folders:
        if f and os.path.isdir(f):
            labels += glob.glob(os.path.join(f, "**", "*DDR*.LBL*"), recursive=True)
            labels += glob.glob(os.path.join(f, "**", "*ddr*.lbl"), recursive=True)
    return sorted(set(labels))


def _find_fmt(name, folder, roots):
    """MCS_DDR1.FMT next to the label, else anywhere under the given roots (one copy is enough)."""
    here = _find(folder, name)
    if here:
        return here
    for root in roots:
        if root and os.path.isdir(root):
            hits = [p for p in glob.glob(os.path.join(root, "**", "*"), recursive=True)
                    if os.path.basename(p).lower() == name.lower()]
            if hits:
                return hits[0]
    return None


# Quality flags (meanings from MCS_DDR1.FMT). A profile is kept when every flag that exists
# in the format file is in its allowed set. "standard" drops profiles with no usable surface
# retrieval, bad pointing geometry and reduced-calibration limb staring; "strict" also drops
# surface retrievals more than 30 deg from nadir; "off" keeps everything with a temperature.
QUALITY_RULES = {
    "standard": {"T_QUAL": {0, 1}, "SURF_QUAL": {0, 1, 2, 3}, "GQUAL": {0, 1, 2, 13}, "OBS_QUAL": {0, 2, 3, 4, 5, 6, 7, 10, 17}},
    "strict": {"T_QUAL": {0, 1}, "SURF_QUAL": {0, 1}, "GQUAL": {0, 1, 2, 13}, "OBS_QUAL": {0, 2, 3, 4, 5, 6, 7, 10, 17}},
    "off": {},
}


def iter_profiles(lbl, roots=(), missing=None, quality="standard"):
    """Yield (lat, lon, T_surf_K) for every usable profile in one DDR label's table.

    Reads one row at a time, so a table never has to be held in memory. If the label's
    table or format file is not found, or the .FMT has no surface-temperature column,
    nothing is yielded and the reason is appended to `missing`.
    """
    folder = os.path.dirname(lbl)
    lab = parse_label(lbl)
    tab = _find(folder, lab["table"]) if lab["table"] else None
    fmt = _find_fmt(lab["structure"], folder, (folder, *roots))
    if not tab or not fmt:
        if missing is not None:
            missing.append((os.path.basename(lbl), [n for n, p in ((lab["table"], tab), (lab["structure"], fmt)) if not p]))
        return
    cols = parse_fmt(fmt)
    lat_c, lon_c = _pick(cols, LAT_NAMES), _pick(cols, LON_NAMES)
    t_c = _pick(cols, TSURF_NAMES, _TSURF_LIKE)
    if not (lat_c and lon_c and t_c):
        if missing is not None:
            names = ", ".join(sorted(cols)[:60])
            missing.append((os.path.basename(lbl), [f"lat/lon/surface-T columns in {lab['structure']} (it has: {names})"]))
        return
    # A DDR record (one profile) is ROW_BYTES long and spans many physical lines (a short
    # header, then one line per pressure level), so records are cut by size, not by line.
    # The .FMT start bytes are offsets inside that record.
    with open(tab, "rb") as f:
        f.seek(lab["start_byte"] - 1)  # skip the header before the table
        data = f.read()
    size = lab["row_bytes"]
    if size:
        records = (data[i * size:(i + 1) * size].decode("latin-1") for i in range(-(-len(data) // size)))  # ceil: the last record may be short
    else:
        records = data.decode("latin-1").splitlines()
    rules = {k: (cols[k], ok) for k, ok in QUALITY_RULES[quality].items() if k in cols}
    for rec in records:
        lat, lon, t = _field(rec, lat_c), _field(rec, lon_c), _field(rec, t_c)
        if lat is None or lon is None or t is None:
            continue
        if any((v := _field(rec, c)) is None or int(v) not in ok for c, ok in rules.values()):
            continue
        yield lat, lon, t


class MCS:
    def __init__(self, folder=DEFAULT_FOLDER, extra_folders=()):
        self.profiles = []  # (lat, lon, t_surf_k)
        self.missing = []
        folders = [f for f in (folder, *extra_folders) if f and os.path.isdir(f)]
        # DDR archives nest the .LBL/.TAB inside subfolders, so walk each root recursively.
        for lbl in find_labels(folders):
            self.profiles.extend(iter_profiles(lbl, folders, self.missing))

    def query(self, lat, lon, radius_km=200):
        if not self.profiles:
            return {k: None for k in OUTPUTS}
        box = bbox_deg(lat, lon, radius_km)
        ts = [t for plat, plon, t in self.profiles if within(lat, lon, plat, plon, radius_km, box)]
        if not ts:
            return {k: None for k in OUTPUTS}
        return {
            "mcs_surface_temp_k_mean": sum(ts) / len(ts),
            "mcs_surface_temp_k_min": min(ts),
            "mcs_surface_temp_k_max": max(ts),
            "mcs_profiles": len(ts),
        }
