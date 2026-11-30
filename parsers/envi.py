"""ENVI header + raw raster access (used by CRISM MRDR tiles; PDS ships a .HDR beside each .IMG).

Only what is needed is read: a single pixel is fetched with seek(), so a 600 MB tile is never loaded.
Supports BSQ (what CRISM MRDRs use), BIL and BIP interleave, int/float types, both byte orders.
"""
from __future__ import annotations

import os
import re
import struct

# ENVI "data type" code -> (struct char, bytes)
DTYPES = {1: ("B", 1), 2: ("h", 2), 3: ("i", 4), 4: ("f", 4), 5: ("d", 8),
          12: ("H", 2), 13: ("I", 4), 14: ("q", 8), 15: ("Q", 8)}


def parse_header(path):
    """ENVI .hdr -> dict with lower-cased keys; {a, b, c} lists (possibly multi-line) become Python lists."""
    text = open(path, errors="replace").read()
    out = {}
    pos = 0
    for m in re.finditer(r"^\s*([A-Za-z_][\w \-]*?)\s*=\s*", text, re.M):
        if m.start() < pos:
            continue
        key, i = m.group(1).strip().lower(), m.end()
        if text[i:i + 1] == "{":
            j = text.index("}", i)
            raw = text[i + 1:j]
            pos = j
            out[key] = [s.strip() for s in raw.replace("\n", " ").split(",") if s.strip()]
        else:
            j = text.find("\n", i)
            j = len(text) if j < 0 else j
            out[key] = text[i:j].strip()
            pos = j
    return out


class Raster:
    def __init__(self, img_path, hdr_path=None):
        hdr_path = hdr_path or os.path.splitext(img_path)[0] + ".hdr"
        if not os.path.exists(hdr_path):
            alt = os.path.splitext(img_path)[0] + ".HDR"
            hdr_path = alt if os.path.exists(alt) else hdr_path
        self.hdr = parse_header(hdr_path)
        h = self.hdr
        self.samples, self.lines, self.bands = int(h["samples"]), int(h["lines"]), int(h.get("bands", 1))
        self.char, self.size = DTYPES[int(h["data type"])]
        self.fmt = ("<" if int(h.get("byte order", 0)) == 0 else ">") + self.char
        self.interleave = h.get("interleave", "bsq").lower()
        self.offset = int(h.get("header offset", 0))
        self.band_names = [n.strip() for n in h.get("band names", [])]
        self.path = img_path
        self._f = None

    def _open(self):
        if self._f is None:
            self._f = open(self.path, "rb")
        return self._f

    def close(self):
        if self._f:
            self._f.close()
            self._f = None

    def index(self, band, line, sample):
        if self.interleave == "bsq":
            return (band * self.lines + line) * self.samples + sample
        if self.interleave == "bil":
            return (line * self.bands + band) * self.samples + sample
        return (line * self.samples + sample) * self.bands + band   # bip

    def value(self, band, line, sample):
        if not (0 <= band < self.bands and 0 <= line < self.lines and 0 <= sample < self.samples):
            return None
        f = self._open()
        f.seek(self.offset + self.index(band, line, sample) * self.size)
        raw = f.read(self.size)
        return struct.unpack(self.fmt, raw)[0] if len(raw) == self.size else None

    def find_band(self, pattern):
        """Index of the first band whose name matches the regex, else None."""
        rx = re.compile(pattern, re.I)
        for i, n in enumerate(self.band_names):
            if rx.search(n):
                return i
        return None
