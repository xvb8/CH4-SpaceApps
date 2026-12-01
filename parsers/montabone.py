"""Montabone et al. Mars dust climatology -> mean column dust optical depth per location.

Reads the regularly kriged "dustscenario" netCDF-3 files (tools/montabone_fetch.py), one per Mars
year: daily maps (60 lat x 120 lon, 3 deg) of
    cdodtot  IR-absorption column dust optical depth, whole atmospheric column
    cdod610  the same normalised to a 610 Pa reference pressure
The criterion value is the mean of `cdodtot` over every day of every file found (so adding more
Mars years averages them). Note it is an infrared (9.3 um) optical depth, not the visible 550 nm
depth that Earth aerosol products (e.g. MIDAS) report; visible values are roughly 2x larger.
Reading needs scipy (scipy.io.netcdf_file); the files are classic netCDF, so no HDF5 library is needed.
"""
from __future__ import annotations

import glob
import os

from parsers.geo import DATA_ROOT

DEFAULT_FOLDER = os.path.join(DATA_ROOT, "montabone")
VARIABLE = "cdodtot"


class Montabone:
    def __init__(self, folder=DEFAULT_FOLDER, variable=VARIABLE):
        import numpy as np
        from scipy.io import netcdf_file
        files = sorted(glob.glob(os.path.join(folder, "dustscenario_*.nc")))
        if not files:
            raise FileNotFoundError(f"no dustscenario_*.nc files in {folder} (run tools/montabone_fetch.py)")
        self.files = files
        total, count = None, None
        for f in files:
            nc = netcdf_file(f, "r", mmap=False)
            lat = np.array(nc.variables["latitude"].data, dtype=float)
            lon = np.array(nc.variables["longitude"].data, dtype=float)
            a = np.array(nc.variables[variable].data, dtype=float)      # (time, lat, lon)
            nc.close()
            a[(a < 0) | ~np.isfinite(a) | (a > 1e5)] = np.nan            # fill values -> missing
            s, n = np.nansum(a, axis=0), np.sum(np.isfinite(a), axis=0)
            total = s if total is None else total + s
            count = n if count is None else count + n
        with np.errstate(invalid="ignore", divide="ignore"):
            self.mean = np.where(count > 0, total / count, np.nan)       # (lat, lon)
        self.lat, self.lon = lat, lon
        self._np = np

    def at(self, lat, lon):
        """Nearest-cell mean optical depth, or None where the maps have no data."""
        np = self._np
        i = int(np.abs(self.lat - lat).argmin())
        d = np.abs(((self.lon - lon + 180.0) % 360.0) - 180.0)
        j = int(d.argmin())
        v = self.mean[i, j]
        return None if not np.isfinite(v) else float(v)
