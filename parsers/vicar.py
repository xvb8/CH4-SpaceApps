"""VICAR image reader (the "raw numeric" format of the ASU/JMARS TES mineral maps).

A VICAR file starts with an ASCII label of LBLSIZE bytes made of KEY=VALUE pairs (LBLSIZE, FORMAT,
NL, NS, NB, ORG, HOST, INTFMT, REALFMT, RECSIZE, N1/N2...), followed by the pixels. Whole maps here
are small (1440 x 720), so the image is read into an array.array.
"""
from __future__ import annotations

import array
import re
import sys

TYPES = {"BYTE": ("B", 1), "HALF": ("h", 2), "FULL": ("i", 4), "REAL": ("f", 4), "DOUB": ("d", 8)}


def parse_label(raw):
    head = raw[:64].decode("latin-1")
    m = re.search(r"LBLSIZE\s*=\s*(\d+)", head)
    if not m:
        raise ValueError("not a VICAR file (no LBLSIZE)")
    size = int(m.group(1))
    text = raw[:size].decode("latin-1")
    lab = {}
    for k, v in re.findall(r"(\w+)=('(?:[^']|'')*'|[^\s']+)", text):
        lab.setdefault(k.upper(), v.strip("'"))      # first occurrence = the main label (history tasks repeat keys)
    lab["_size"] = size
    return lab


class Vicar:
    def __init__(self, path):
        raw = open(path, "rb").read()
        lab = parse_label(raw)
        self.label = lab
        self.nl, self.ns = int(lab["NL"]), int(lab["NS"])
        self.nb = int(lab.get("NB", 1))
        char, size = TYPES[lab.get("FORMAT", "BYTE").upper()]
        body = raw[lab["_size"] + int(lab.get("NLB", 0)) * int(lab.get("RECSIZE", 0)):]
        n = self.nl * self.ns
        self.pix = array.array(char)
        self.pix.frombytes(body[:n * size])
        # Sun/PC-style HOST/INTFMT/REALFMT say whether the file is big- or little-endian
        fmt = (lab.get("REALFMT") if char in "fd" else lab.get("INTFMT")) or ""
        little = fmt.upper() in ("RIEEE", "LOW") or lab.get("HOST", "").upper() in ("X86-LINUX", "X86-64-LINUX", "WIN-64", "WIN-32", "LINUX", "MACOSX")
        if little != (sys.byteorder == "little") and size > 1:
            self.pix.byteswap()
        if len(self.pix) < n:
            raise ValueError(f"{path}: expected {n} pixels, found {len(self.pix)}")

    def at(self, line, sample):
        return self.pix[line * self.ns + sample]


class GlobalMap:
    """A global equirectangular VICAR map; `value(lat, lon)` for planetocentric degrees east.

    west_lon is the longitude of the left edge: 0 for the BBOX=0,-90,360,90 request used by
    tools/tes_asu_fetch.py, -180 for a -180..180 map. Rows run north to south.
    """
    def __init__(self, path, west_lon=0.0, nodata=()):
        self.v = Vicar(path)
        self.west = west_lon
        self.nodata = set(nodata)

    def value(self, lat, lon):
        x = ((lon - self.west) % 360.0) / 360.0 * self.v.ns
        y = (90.0 - lat) / 180.0 * self.v.nl
        i, j = min(int(y), self.v.nl - 1), min(int(x), self.v.ns - 1)
        val = self.v.at(max(i, 0), j)
        return None if (val != val or val in self.nodata) else float(val)
