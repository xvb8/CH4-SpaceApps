"""MERRA-2 dust aerosol optical depth (Earth) -> mean DUEXTTAU per location.

Reads the monthly aerosol diagnostics collection M2TMNXAER (GES DISC, 0.5 x 0.625 deg, global),
variable DUEXTTAU = dust extinction aerosol optical thickness at 550 nm (dimensionless),
from every *.nc4 / *.nc file in data/real/merra2/ (any number of months/years; they are averaged).
Needs netCDF4 or h5py (the files are netCDF-4 / HDF5).

This is a VISIBLE (550 nm) optical depth; the Mars dust values (Montabone CDOD) are infrared (9.3 um).
`mean_aod` returns the raw 550 nm value; the grid builder applies a visible->IR factor.
"""
from __future__ import annotations

import glob
import os

from parsers.geo import DATA_ROOT

DEFAULT_FOLDER = os.path.join(DATA_ROOT, "merra2")
VARIABLE = "DUEXTTAU"


def _read_file(path, variable=VARIABLE):
    """-> (lat[], lon[], array[time, lat, lon]) as float64 with fill values as NaN."""
    import numpy as np
    try:
        import netCDF4
        with netCDF4.Dataset(path) as ds:
            lat = np.array(ds.variables["lat"][:], dtype=float)
            lon = np.array(ds.variables["lon"][:], dtype=float)
            a = np.ma.filled(np.ma.asarray(ds.variables[variable][:], dtype=float), np.nan)
    except ImportError:
        import h5py
        with h5py.File(path, "r") as f:
            lat, lon = f["lat"][:].astype(float), f["lon"][:].astype(float)
            a = f[variable][:].astype(float)
    if a.ndim == 2:
        a = a[None]
    a[(a < 0) | (a > 1e10) | ~np.isfinite(a)] = np.nan          # MERRA-2 fill value is 1e15
    return lat, lon, a


class Merra2Dust:
    def __init__(self, folder=DEFAULT_FOLDER, variable=VARIABLE):
        import numpy as np
        self._np = np
        files = sorted(glob.glob(os.path.join(folder, "*.nc4")) + glob.glob(os.path.join(folder, "*.nc")))
        if not files:
            raise FileNotFoundError(f"no MERRA-2 files (M2TMNXAER *.nc4) in {folder}")
        self.files = files
        total = count = None
        for f in files:
            lat, lon, a = _read_file(f, variable)
            s, n = np.nansum(a, axis=0), np.sum(np.isfinite(a), axis=0)
            total = s if total is None else total + s
            count = n if count is None else count + n
        self.lat, self.lon = lat, lon
        with np.errstate(invalid="ignore", divide="ignore"):
            self.mean = np.where(count > 0, total / count, np.nan)        # (lat, lon)

    def mean_aod(self, lat, lon, half_deg):
        """Mean AOD over the box lat+-half_deg, lon+-half_deg (None if no data)."""
        np = self._np
        la = (self.lat >= lat - half_deg) & (self.lat <= lat + half_deg)
        lo_deg = ((self.lon - (lon - half_deg) + 180) % 360) - 180 + (lon - half_deg)   # wrap longitudes
        lo = (lo_deg >= lon - half_deg) & (lo_deg <= lon + half_deg)
        blk = self.mean[np.ix_(la, lo)]
        ok = blk[np.isfinite(blk)]
        return float(ok.mean()) if ok.size else None
