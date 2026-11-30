"""CRISM map-projected multispectral RDR (MRDR) tiles.

Each tile is an ENVI raster (.IMG + .HDR) with a PDS3 .LBL, one equirectangular 5x5 degree bin
(e.g. T1511_MRRSU_35N303_0327_4). Product subtypes in a folder:
    MRRAL  reflectance (72 bands)      MRRDE  derived/summary parameters      MRRSU  summary parameters
    MRRWV  wavelength table (no image)
The parameter products carry named bands in their .HDR ("band names"); parameters are picked by
name (D2300, BD2210, BD1900, SINDEX, BD2100, BD2500, BD3900 ...), so no band order is assumed.
MISSING_CONSTANT is 65535 in the label; non-finite values and that constant are treated as no data.
"""
from __future__ import annotations

import math
import os
import re

from parsers import envi

PARAMS = ("D2300", "BD2210", "BD1900", "SINDEX", "BD2100", "BD2500", "BD3900")


def parse_label(lbl):
    """The few PDS3 keywords needed to place and read a tile."""
    t = open(lbl, errors="replace").read()

    def num(key):
        m = re.search(rf"^\s*{key}\s*=\s*(-?[\d.]+)", t, re.M)
        return float(m.group(1)) if m else None
    lab = {k: num(k) for k in ("MINIMUM_LATITUDE", "MAXIMUM_LATITUDE", "WESTERNMOST_LONGITUDE",
                               "EASTERNMOST_LONGITUDE", "MISSING_CONSTANT", "LINES", "LINE_SAMPLES", "BANDS")}
    m = re.search(r'^\s*\^IMAGE\s*=\s*"?([^"\s]+)', t, re.M)
    lab["image"] = m.group(1) if m else None
    return lab


class Tile:
    def __init__(self, lbl):
        self.lbl = lbl
        lab = self.lab = parse_label(lbl)
        folder = os.path.dirname(lbl)
        stem = os.path.splitext(os.path.basename(lbl))[0]
        img = os.path.join(folder, lab["image"]) if lab["image"] else os.path.join(folder, stem + ".img")
        if not os.path.exists(img):   # PDS3 labels quote upper-case names, archives serve lower-case
            for cand in (stem + ".img", stem + ".IMG", os.path.basename(img).lower()):
                if os.path.exists(os.path.join(folder, cand)):
                    img = os.path.join(folder, cand)
                    break
        self.raster = envi.Raster(img)
        self.south, self.north = lab["MINIMUM_LATITUDE"], lab["MAXIMUM_LATITUDE"]
        self.west, self.east = lab["WESTERNMOST_LONGITUDE"], lab["EASTERNMOST_LONGITUDE"]
        self.missing = lab["MISSING_CONSTANT"]
        self.bands = {}
        for p in PARAMS:
            b = self.raster.find_band(rf"(^|[^A-Za-z0-9]){p}([^A-Za-z0-9]|$)")
            if b is not None:
                self.bands[p] = b

    def contains(self, lat, lon):
        lon = ((lon - self.west) % 360.0) + self.west
        return self.south <= lat <= self.north and self.west <= lon <= self.east

    def value(self, lat, lon, param):
        b = self.bands.get(param)
        if b is None or not self.contains(lat, lon):
            return None
        r = self.raster
        lon = ((lon - self.west) % 360.0) + self.west
        line = min(int((self.north - lat) / (self.north - self.south) * r.lines), r.lines - 1)
        samp = min(int((lon - self.west) / (self.east - self.west) * r.samples), r.samples - 1)
        v = r.value(b, line, samp)
        if v is None or not math.isfinite(v) or (self.missing is not None and v == self.missing):
            return None
        return v

    def mean(self, lat, lon, half_deg, param, n=5):
        """Mean over an n x n sample window of half-width `half_deg` (a grid cell is far coarser than a pixel)."""
        vals = []
        for i in range(n):
            for j in range(n):
                dy = (i / (n - 1) - 0.5) * 2 * half_deg
                dx = (j / (n - 1) - 0.5) * 2 * half_deg
                v = self.value(lat + dy, lon + dx, param)
                if v is not None:
                    vals.append(v)
        return sum(vals) / len(vals) if vals else None
