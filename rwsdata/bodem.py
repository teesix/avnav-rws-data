# SPDX-License-Identifier: GPL-3.0-or-later
"""Bodemkaart uit de RWS-vaklodingen (Deltares OpenEarth, 20 m, m t.o.v. NAP).

Per kaartblad wordt de meest recente meting per cel genomen, met een stap van
100 m gelezen, en daarna gemiddeld naar het doelraster van het gebied."""
import re
import sys
import urllib.request

import netCDF4
import numpy as np

CATALOGUS = "https://opendap.deltares.nl/thredds/catalog/opendap/rijkswaterstaat/vaklodingen/catalog.xml"
DAP = "https://opendap.deltares.nl/thredds/dodsC/opendap/rijkswaterstaat/vaklodingen/"
STAP = 5  # 5 x 20 m = 100 m


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def kaartbladen() -> list:
    with urllib.request.urlopen(CATALOGUS, timeout=120) as r:
        xml = r.read().decode()
    return sorted(set(re.findall(r'name="(vaklodingenKB[0-9_]+\.nc)"', xml)))


def maak_bodem(grenzen: dict, lats: np.ndarray, lons: np.ndarray):
    """Gemiddelde bodemligging (m NAP) per doelcel, NaN waar geen meting is,
    plus het jaar van de meting (mediaan per doelcel)."""
    nj, ni = len(lats), len(lons)
    dlat, dlon = lats[1] - lats[0], lons[1] - lons[0]
    som = np.zeros(nj * ni)
    aantal = np.zeros(nj * ni)
    jaren = np.zeros(nj * ni)
    gebruikt = []
    for naam in kaartbladen():
        try:
            with netCDF4.Dataset(DAP + naam) as ds:
                la = np.ma.filled(ds["lat"][::STAP, ::STAP], np.nan)
                lo = np.ma.filled(ds["lon"][::STAP, ::STAP], np.nan)
                if (np.nanmax(la) < grenzen["min_lat"] or np.nanmin(la) > grenzen["max_lat"]
                        or np.nanmax(lo) < grenzen["min_lon"] or np.nanmin(lo) > grenzen["max_lon"]):
                    continue
                z = np.ma.filled(ds["z"][:, ::STAP, ::STAP].astype(np.float64), np.nan)
                dagen = np.asarray(ds["time"][:], dtype=np.float64)
        except Exception as e:
            log(f"  {naam}: overgeslagen ({type(e).__name__}: {e})")
            continue
        z[np.abs(z) > 1e3] = np.nan
        laatste = np.full(z.shape[1:], np.nan)
        jaar = np.full(z.shape[1:], np.nan)
        for t in np.argsort(dagen):
            ok = np.isfinite(z[t])
            laatste[ok] = z[t][ok]
            jaar[ok] = 1970 + dagen[t] / 365.25
        ok = np.isfinite(laatste) & np.isfinite(la) & np.isfinite(lo)
        j = np.rint((la[ok] - lats[0]) / dlat).astype(int)
        i = np.rint((lo[ok] - lons[0]) / dlon).astype(int)
        binnen = (j >= 0) & (j < nj) & (i >= 0) & (i < ni)
        idx = j[binnen] * ni + i[binnen]
        np.add.at(som, idx, laatste[ok][binnen])
        np.add.at(aantal, idx, 1)
        np.add.at(jaren, idx, jaar[ok][binnen])
        gebruikt.append(naam)
        log(f"  {naam}: {int(binnen.sum())} punten")
    with np.errstate(invalid="ignore", divide="ignore"):
        bodem = (som / aantal).reshape(nj, ni)
        jaar = (jaren / aantal).reshape(nj, ni)
    return bodem, jaar, gebruikt
