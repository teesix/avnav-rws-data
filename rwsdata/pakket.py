# SPDX-License-Identifier: GPL-3.0-or-later
"""Schrijven van gebiedspakketten.

Formaat (versie 1): een JSON-index plus binaire bestanden met int16
little-endian waarden, gzip-gecomprimeerd. Ontbrekend = -32768.
Stroming/waterstand: volgorde [veld][uur][rij][kolom], rij 0 = zuidelijkste
breedte, kolom 0 = westelijkste lengte. Velden u, v (m/s x 100) en wl (m x 1000).
Een cel met u/v maar zonder wl is op dat uur drooggevallen; zonder u/v is land.
Per run zijn er varianten (rooster x tijdstap), elk een eigen bestand; de index
noemt ze onder "varianten" met stap_min, minuten (na de run) en raster. Bovenin
de index staat de eerste variant, zodat lezers van de eerste opzet blijven werken.
Bodem: [rij][kolom], m NAP x 100 (positief = boven NAP)."""
import gzip
import hashlib
import json
import os

import numpy as np

ONTBREEKT = -32768
VERSIE = 1


def naar_int16(a: np.ndarray, schaal: float) -> np.ndarray:
    uit = np.full(a.shape, ONTBREEKT, dtype="<i2")
    ok = np.isfinite(a)
    uit[ok] = np.clip(np.rint(a[ok] / schaal), -32767, 32767).astype("<i2")
    return uit


def schrijf_gz(pad: str, arr: np.ndarray) -> int:
    with gzip.GzipFile(pad, "wb", compresslevel=9, mtime=0) as f:
        f.write(np.ascontiguousarray(arr).tobytes())
    return os.path.getsize(pad)


def sha256(pad: str) -> str:
    """Controlegetal van een bestand; de plugin vergelijkt het na de download."""
    h = hashlib.sha256()
    with open(pad, "rb") as f:
        for blok in iter(lambda: f.read(1 << 20), b""):
            h.update(blok)
    return h.hexdigest()


def raster_info(lats, lons) -> dict:
    return {"lat0": round(float(lats[0]), 6), "lon0": round(float(lons[0]), 6),
            "dlat": round(float(lats[1] - lats[0]), 6), "dlon": round(float(lons[1] - lons[0]), 6),
            "nlat": int(len(lats)), "nlon": int(len(lons))}


def schrijf_json(pad: str, data: dict):
    with open(pad, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
