"""TES mineral maps (ASU/JMARS global VICAR maps) -> Rocks and minerals classes per grid cell.

Files come from tools/tes_asu_fetch.py --rocks: one 2880 x 1440 float map per mineral
(TES_<Mineral>_numeric_2880x1440.vicar, 8 px/deg, west edge -180, row 0 = 90N). Pixel values are
surface fractions (about 0-0.3; the ASU olivine/pyroxene/plagioclase maps are Bandfield-style
mineral abundances). Any negative value (the files use -1.0) means TES has no usable retrieval there.
A real 0.0 means "none detected", which is not proof of absence: dusty regions such as Tharsis
read 0 in every layer.

Classes (js/criteria.js `rocks` parts), each a sum of the layers listed in CLASSES:
    basaltic   olivine + clinopyroxene + orthopyroxene + plagioclase   (the sum is a modelling choice)
    carbonate  carbonate
    sulfate    sulfate
    silica     quartz
Phyllosilicates / clay has no TES layer and is left unscored.
A class needs every one of its layers in a cell, so cells compare like with like.
"""
from __future__ import annotations

import os

from parsers.geo import DATA_ROOT
from parsers.vicar import Vicar, parse_label

DEFAULT_FOLDER = os.path.join(DATA_ROOT, "tes")
PPD = 8                      # pixels per degree of the 2880 x 1440 maps
WIDTH, HEIGHT = 2880, 1440
FILE = "TES_{}_numeric_{}x{}.vicar"
CLASSES = {
    "basaltic": ["Olivine", "Clinopyroxene", "Orthopyroxene", "Plagioclase"],
    "carbonate": ["Carbonate"],
    "sulfate": ["Sulfate"],
    "silica": ["Quartz"],
}
LAYERS = sorted({m for ms in CLASSES.values() for m in ms})


def expected_size(label_size):
    return label_size + WIDTH * HEIGHT * 4


class TES:
    def __init__(self, folder=DEFAULT_FOLDER):
        self.folder = folder
        self.maps, self.problems = {}, []
        for name in LAYERS:
            path = os.path.join(folder, FILE.format(name, WIDTH, HEIGHT))
            if not os.path.exists(path):
                continue
            try:
                # check the declared size first: a cut-short download otherwise fails with a confusing error
                with open(path, "rb") as f:
                    lab = parse_label(f.read(256))
                size = os.path.getsize(path)
                if size != expected_size(lab["_size"]):
                    self.problems.append(f"{os.path.basename(path)}: incomplete download ({size} bytes, "
                                         f"expected {expected_size(lab['_size'])}); delete it and run tools/tes_asu_fetch.py --rocks again")
                    continue
                v = Vicar(path)
                if (v.nl, v.ns) != (HEIGHT, WIDTH):
                    self.problems.append(f"{os.path.basename(path)}: is {v.ns}x{v.nl}, expected {WIDTH}x{HEIGHT}")
                    continue
            except (ValueError, KeyError, OSError) as e:
                self.problems.append(f"{os.path.basename(path)}: {e}")
                continue
            self.maps[name] = v.pix
        self.classes = [c for c, ms in CLASSES.items() if all(m in self.maps for m in ms)]

    def cell_mean(self, name, lat0, lat1, lon0, lon1, min_valid):
        """(mean of valid pixels, valid fraction) over a lat/lon box; mean is None below min_valid."""
        pix = self.maps[name]
        r0 = max(0, int(round((90.0 - lat1) * PPD)))
        r1 = min(HEIGHT, max(r0 + 1, int(round((90.0 - lat0) * PPD))))
        c0 = max(0, int(round((lon0 + 180.0) * PPD)))
        c1 = min(WIDTH, max(c0 + 1, int(round((lon1 + 180.0) * PPD))))
        total, n = 0.0, 0
        for r in range(r0, r1):
            for x in pix[r * WIDTH + c0:r * WIDTH + c1]:
                if x >= 0.0:           # negatives are nodata; NaN fails the comparison too
                    total += x
                    n += 1
        frac = n / ((r1 - r0) * (c1 - c0))
        return (total / n if n and frac >= min_valid else None), frac

    def cell(self, lat, lon, step, min_valid=0.5):
        """{class: value} for the cell centred on (lat, lon); classes without full data are omitted."""
        la0, la1, lo0, lo1 = lat - step / 2, lat + step / 2, lon - step / 2, lon + step / 2
        out = {}
        for cls in self.classes:
            vals = [self.cell_mean(m, la0, la1, lo0, lo1, min_valid)[0] for m in CLASSES[cls]]
            if all(v is not None for v in vals):
                out[cls] = sum(vals)
        return out
