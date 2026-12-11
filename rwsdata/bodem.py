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
STAP = 1  # volle resolutie (20 m)
STOP_NA = 3  # stop per kaartblad na zoveel oudere metingen zonder nieuwe punten


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def dag_naar_iso(dag: float) -> str:
    """Dagen sinds 1970-01-01 (tijdas van de vaklodingen) als datum JJJJ-MM-DD."""
    return (np.datetime64("1970-01-01") + np.timedelta64(int(round(dag)), "D")).astype(str)


def laatste_meting(naam: str) -> str:
    """Datum van de nieuwste meting in een kaartblad, zonder de bodem zelf te lezen."""
    with netCDF4.Dataset(DAP + naam) as ds:
        return dag_naar_iso(float(np.nanmax(np.asarray(ds["time"][:], dtype=np.float64))))


def kaartbladen() -> list:
    with urllib.request.urlopen(CATALOGUS, timeout=120) as r:
        xml = r.read().decode()
    return sorted(set(re.findall(r'name="(vaklodingenKB[0-9_]+\.nc)"', xml)))


def maak_bodem(grenzen: dict, lats: np.ndarray, lons: np.ndarray):
    """Per doelcel: gemiddelde bodem en ondiepste bodem (m NAP), en het gemiddelde meetjaar.
    Geeft ook de gebruikte kaartbladen met hun nieuwste meetdatum, en de bladen buiten het gebied.
    Per kaartblad wordt per punt de meest recente meting genomen. De metingen worden van
    nieuw naar oud gelezen; na STOP_NA oudere metingen zonder nieuwe punten stopt het blad."""
    nj, ni = len(lats), len(lons)
    dlat, dlon = lats[1] - lats[0], lons[1] - lons[0]
    som = np.zeros(nj * ni)
    aantal = np.zeros(nj * ni)
    jaren = np.zeros(nj * ni)
    hoogste = np.full(nj * ni, -np.inf)
    gebruikt, buiten, overgeslagen = {}, [], []
    for naam in kaartbladen():
        try:
            with netCDF4.Dataset(DAP + naam) as ds:
                # eerst grof kijken of het blad het gebied raakt
                la = np.ma.filled(ds["lat"][::25, ::25], np.nan)
                lo = np.ma.filled(ds["lon"][::25, ::25], np.nan)
                if (np.nanmax(la) < grenzen["min_lat"] - 0.01 or np.nanmin(la) > grenzen["max_lat"] + 0.01
                        or np.nanmax(lo) < grenzen["min_lon"] - 0.01 or np.nanmin(lo) > grenzen["max_lon"] + 0.01):
                    buiten.append(naam)
                    continue
                la = np.ma.filled(ds["lat"][::STAP, ::STAP], np.nan)
                lo = np.ma.filled(ds["lon"][::STAP, ::STAP], np.nan)
                dagen = np.asarray(ds["time"][:], dtype=np.float64)
                laatste = np.full(la.shape, np.nan)
                jaar = np.full(la.shape, np.nan)
                leeg = 0
                gelezen = 0
                for t in np.argsort(dagen)[::-1]:
                    z = np.ma.filled(ds["z"][t, ::STAP, ::STAP].astype(np.float64), np.nan)
                    gelezen += 1
                    z[np.abs(z) > 1e3] = np.nan
                    nieuw = np.isfinite(z) & np.isnan(laatste)
                    laatste[nieuw] = z[nieuw]
                    jaar[nieuw] = 1970 + dagen[t] / 365.25
                    leeg = 0 if nieuw.sum() > 0.001 * laatste.size else leeg + 1
                    if leeg >= STOP_NA:
                        break
        except Exception as e:
            log(f"  {naam}: overgeslagen ({type(e).__name__}: {e})")
            overgeslagen.append(naam)
            continue
        ok = np.isfinite(laatste) & np.isfinite(la) & np.isfinite(lo)
        j = np.rint((la[ok] - lats[0]) / dlat).astype(int)
        i = np.rint((lo[ok] - lons[0]) / dlon).astype(int)
        binnen = (j >= 0) & (j < nj) & (i >= 0) & (i < ni)
        idx = j[binnen] * ni + i[binnen]
        np.add.at(som, idx, laatste[ok][binnen])
        np.add.at(aantal, idx, 1)
        np.add.at(jaren, idx, jaar[ok][binnen])
        np.maximum.at(hoogste, idx, laatste[ok][binnen])
        if binnen.any():
            gebruikt[naam] = dag_naar_iso(float(dagen.max()))
        else:
            buiten.append(naam)
        log(f"  {naam}: {int(binnen.sum())} punten uit {gelezen} van {len(dagen)} metingen")
    with np.errstate(invalid="ignore", divide="ignore"):
        bodem = (som / aantal).reshape(nj, ni)
        jaar = (jaren / aantal).reshape(nj, ni)
    ondiepst = np.where(aantal > 0, hoogste, np.nan).reshape(nj, ni)
    return bodem, ondiepst, jaar, gebruikt, buiten, overgeslagen
