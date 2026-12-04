"""Gruber (2012) Global Permafrost Zonation Index (PZI), raw binary grid.

Files (data/real/gruber/): PZI.flt + PZI.hdr  (3.1 GB, 43200 x 18000, 30 arc-second, 60 S - 90 N,
32-bit little-endian floats, row 0 = north).  Values: 0 = no permafrost (background), 0.01 = fringe of
uncertainty, 0.1-1.0 = permafrost zonation index; -9999 = no data.
Gruber, S. (2012) The Cryosphere 6, 221-233, doi:10.5194/tc-6-221-2012.

The file is memory-mapped, so only the blocks asked for are read.  `mean_index` is the mean over a
box (no-data excluded; 0 and 0.01 count as ~no permafrost), a 0-1 permafrost likelihood.
"""
import os

from parsers.geo import DATA_ROOT

DEFAULT_DIR = os.path.join(DATA_ROOT, "gruber")


def read_header(path):
    h = {}
    for line in open(path):
        p = line.split()
        if len(p) >= 2:
            h[p[0].lower()] = p[1]
    return h


class Gruber:
    def __init__(self, folder=DEFAULT_DIR):
        import numpy as np
        flt, hdr = os.path.join(folder, "PZI.flt"), os.path.join(folder, "PZI.hdr")
        if not (os.path.exists(flt) and os.path.exists(hdr)):
            raise FileNotFoundError(f"{flt} and PZI.hdr (Gruber 2012 raw PZI grid)")
        h = read_header(hdr)
        self.ncols, self.nrows = int(h["ncols"]), int(h["nrows"])
        self.x0, self.y0, self.cs = float(h["xllcorner"]), float(h["yllcorner"]), float(h["cellsize"])
        self.nodata = float(h.get("nodata_value", -9999))
        self.south = self.y0
        self.north = self.y0 + self.nrows * self.cs
        if os.path.getsize(flt) != self.ncols * self.nrows * 4:
            raise ValueError("PZI.flt size does not match PZI.hdr (incomplete download?)")
        self._np = np
        self._a = np.memmap(flt, dtype="<f4", mode="r", shape=(self.nrows, self.ncols))

    def mean_index(self, lat, lon, half_deg):
        """Mean PZI over the box lat+-half_deg, lon+-half_deg (None if outside the grid or all no-data)."""
        np = self._np
        lo, hi = lat - half_deg, lat + half_deg
        if hi <= self.south or lo >= self.north:
            return None
        r0 = max(0, int(round((self.north - min(hi, self.north)) / self.cs)))
        r1 = min(self.nrows, int(round((self.north - max(lo, self.south)) / self.cs)))
        c0 = max(0, int(round(((lon - half_deg) - self.x0) / self.cs)))
        c1 = min(self.ncols, int(round(((lon + half_deg) - self.x0) / self.cs)))
        if r1 <= r0 or c1 <= c0:
            return None
        blk = np.asarray(self._a[r0:r1, c0:c1], dtype=np.float64)
        ok = blk[(blk != self.nodata) & (blk >= 0)]
        if ok.size == 0:
            return None
        return float(ok.mean())
