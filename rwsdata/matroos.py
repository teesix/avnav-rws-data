# SPDX-License-Identifier: GPL-3.0-or-later
"""Ophalen van DCSM-FM 100 m bij NOOS-Matroos.

Gebaseerd op generate_dcsm_gribs.py van signalk-router-data (c) 2026 Marcel
Verpaalen, GPL-3.0-or-later (https://github.com/marcelrv/signalk-router-data).
Overgenomen inzichten: get_matroos.php snijdt op de server uit; alleen runs uit
get_anal_times.php opvragen (get_matroos beantwoordt ook niet-bestaande runs);
het globale attribuut analysis_time controleren; per verzoek hooguit ~25 stappen.
Gemeten (probe_stap.py, dec. 2026): het model levert elke 10 minuten een veld;
stridetime telt in eenheden van 5 minuten (2 = 10 min, 6 = 30 min, 12 = elk uur). Toegevoegd: de waterstand (veld 'sep').
"""
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

import netCDF4
import numpy as np

BASIS = "https://noos.matroos.rws.nl/direct"
DATABASE = "maps2d"
BRON = "dcsm7_harmonie_bf_f2w_zuno"
VELDEN = ("velu", "velv", "sep")
MARGE_GRADEN = 0.03
BRON_STAP_MIN = 10   # kleinste stap die het model levert
STRIDE_EENHEID_MIN = 5
STUK_STAPPEN = 24
TIMEOUT_S = 180
POGINGEN = 3
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


class GeenData(Exception):
    """Matroos heeft geen data meer voor de gevraagde periode (einde run)."""


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def lijst_runs(dagen_terug: int = 2) -> list:
    nu = datetime.now(timezone.utc)
    url = (f"{BASIS}/get_anal_times.php?database={DATABASE}&source={BRON}"
           f"&tstart={(nu - timedelta(days=dagen_terug)):%Y%m%d%H%M}&tstop={nu:%Y%m%d%H%M}")
    for poging in range(1, POGINGEN + 1):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                tekst = r.read().decode()
            break
        except Exception as e:
            if poging == POGINGEN:
                raise
            log(f"runs ophalen mislukt ({e}); opnieuw over {30 * poging} s")
            time.sleep(30 * poging)
    return sorted(datetime.strptime(s, "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
                  for s in tekst.split() if s.isdigit() and len(s) == 12)


def _haal_stuk(run, grenzen, t0, t1, doel, stride):
    m = MARGE_GRADEN
    url = (f"{BASIS}/get_matroos.php?source={BRON}&anal={run:%Y%m%d%H%M}"
           f"&from={t0:%Y%m%d%H%M}&to={t1:%Y%m%d%H%M}&stridetime={stride}"
           f"&field={','.join(VELDEN)}&format=nc&coords=WGS84"
           f"&xmin={grenzen['min_lon'] - m:.4f}&xmax={grenzen['max_lon'] + m:.4f}"
           f"&ymin={grenzen['min_lat'] - m:.4f}&ymax={grenzen['max_lat'] + m:.4f}")
    tmp = doel + ".part"
    try:
        subprocess.run(["curl", "-fsS", "-m", str(TIMEOUT_S), "-o", tmp, url], check=True)
        with open(tmp, "rb") as f:
            kop = f.read(400)
        if not kop.startswith((b"CDF", b"\x89HDF")):
            tekst = kop.decode("utf-8", "replace").strip()
            if "geen data" in tekst:
                raise GeenData(tekst)
            raise RuntimeError(f"geen NetCDF: {tekst[:200]!r}")
        os.replace(tmp, doel)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _haal_stuk_met_herhaling(**kw):
    for poging in range(1, POGINGEN + 1):
        try:
            return _haal_stuk(**kw)
        except GeenData:
            raise
        except Exception as e:
            if poging == POGINGEN:
                raise
            log(f"  poging {poging} mislukt ({type(e).__name__}: {e}); opnieuw over {30 * poging} s")
            time.sleep(30 * poging)


def _run_uit_bestand(ds) -> datetime:
    ruw = getattr(ds, "analysis_time", None)
    if ruw is None:
        raise RuntimeError("NetCDF zonder analysis_time; run niet te controleren")
    return datetime.strptime(ruw.strip(), "%Y-%m-%d %H:%M:%S GMT").replace(tzinfo=timezone.utc)


def _minuten(var):
    eenheid = getattr(var, "units", "")
    w = np.ma.filled(var[:], 0).astype(np.float64)
    if eenheid.startswith("minutes since 1970-01-01"):
        return w
    if eenheid.startswith("seconds since 1970-01-01"):
        return w / 60.0
    if eenheid.startswith("hours since 1970-01-01"):
        return w * 60.0
    raise RuntimeError(f"onverwachte tijdseenheid {eenheid!r}")


def haal_run(run: datetime, grenzen: dict, max_uren: int, werkmap: str, stap_min: int = 60) -> dict:
    """Velden velu, velv en sep om de stap_min minuten, van +0 tot +max_uren (of het einde van de run)."""
    if stap_min % BRON_STAP_MIN:
        raise ValueError(f"stap van {stap_min} min is geen veelvoud van {BRON_STAP_MIN} min")
    stride = stap_min // STRIDE_EENHEID_MIN
    stuk_min = STUK_STAPPEN * stap_min
    delen, start, eind = [], 0, max_uren * 60
    try:
        while start <= eind:
            stop = min(start + stuk_min - stap_min, eind)
            doel = os.path.join(werkmap, f"matroos_{run:%Y%m%d%H%M}_{start:04d}.nc")
            t = time.monotonic()
            try:
                _haal_stuk_met_herhaling(run=run, grenzen=grenzen, t0=run + timedelta(minutes=start),
                                         t1=run + timedelta(minutes=stop), doel=doel, stride=stride)
            except GeenData:
                if not delen:
                    raise RuntimeError(f"Matroos heeft geen data voor run {run:%Y%m%d%H%M}")
                break
            delen.append(doel)
            log(f"  +{start / 60:g}..+{stop / 60:g} u: {os.path.getsize(doel) / 1e6:.1f} MB in {time.monotonic() - t:.0f} s")
            start = stop + stap_min

        lat = lon = None
        tijden, stapels = [], {v: [] for v in VELDEN}
        for pad in delen:
            with netCDF4.Dataset(pad) as ds:
                ds.set_auto_mask(True)
                geleverd = _run_uit_bestand(ds)
                if geleverd != run:
                    raise RuntimeError(f"Matroos leverde run {geleverd:%Y%m%d%H%M} in plaats van {run:%Y%m%d%H%M}")
                la = np.ma.filled(ds["y"][:].astype(np.float64), np.nan)
                lo = np.ma.filled(ds["x"][:].astype(np.float64), np.nan)
                if lat is None:
                    lat, lon = la, lo
                elif not (np.array_equal(la, lat, equal_nan=True) and np.array_equal(lo, lon, equal_nan=True)):
                    raise RuntimeError("delen van één run hebben verschillende roosters")
                tijden.append(_minuten(ds["time"]))
                for v in VELDEN:
                    stapels[v].append(ds[v][:])
    finally:
        for pad in delen:
            if os.path.exists(pad):
                os.remove(pad)
    uit = {"lat": lat, "lon": lon, "run_min": (run - EPOCH).total_seconds() / 60.0,
           "tijd": np.concatenate(tijden)}
    for v in VELDEN:
        uit[v] = np.ma.concatenate(stapels[v])
    return uit


def kies_stappen(bron: dict, stap_min: int, min_uren: int, max_uren: int) -> list:
    """[(tijdindex, minuut), ...] voor een aaneengesloten reeks vanaf de run, om de stap_min minuten."""
    gekozen = {}
    for i, m in enumerate(bron["tijd"]):
        minuut = m - bron["run_min"]
        if 0 <= minuut <= max_uren * 60 + 1e-3 and abs(minuut - round(minuut)) < 1e-3 and round(minuut) % stap_min == 0:
            gekozen.setdefault(int(round(minuut)), i)
    if 0 not in gekozen:
        raise RuntimeError("geen tijdstap op de run-tijd")
    laatste = 0
    while laatste + stap_min in gekozen:
        laatste += stap_min
    if laatste < min_uren * 60:
        raise RuntimeError(f"run reikt maar tot +{laatste / 60:g} u (minimaal +{min_uren} u nodig)")
    return [(gekozen[m], m) for m in range(0, laatste + 1, stap_min)]


def kies_uren(bron: dict, min_uren: int, max_uren: int) -> list:
    """[(tijdindex, uur), ...] voor aaneengesloten hele uren vanaf de run."""
    return [(i, m // 60) for i, m in kies_stappen(bron, 60, min_uren, max_uren)]
