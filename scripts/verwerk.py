#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verwerk de nieuwste (of een opgegeven) DCSM-FM-run tot een gebiedspakket."""
import argparse, os, sys, tempfile
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rwsdata import laad_gebied, matroos
from rwsdata.pakket import ONTBREEKT, VERSIE, naar_int16, raster_info, schrijf_gz, schrijf_json, sha256
from rwsdata.raster import bouw_interpolatie, doel_assen, pas_toe

# Controlepunten (lat, lon) voor het logboek
PUNTEN = {"Vliestroom bij Terschelling": (53.32, 5.18), "Marsdiep": (52.98, 4.78),
          "Harlingen haven-uit": (53.18, 5.38), "Wantij Pieterburen": (53.43, 6.33)}


def log(*a):
    print(*a, file=sys.stderr, flush=True)


p = argparse.ArgumentParser()
p.add_argument("--gebied", default="wadden")
p.add_argument("--run", help="YYYYMMDDHHMM; standaard de nieuwste")
p.add_argument("--uit", default="uit")
p.add_argument("--max-uren", type=int)
a = p.parse_args()
os.makedirs(a.uit, exist_ok=True)
g = laad_gebied(a.gebied)
max_u = a.max_uren or g["max_uren"]

runs = matroos.lijst_runs()
if a.run:
    run = datetime.strptime(a.run, "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
    if run not in runs:
        sys.exit(f"run {a.run} staat niet in de lijst van Matroos")
else:
    run = runs[-1]
log(f"run {run:%Y-%m-%d %H:%MZ} (laatste 4: {[f'{r:%d %H}u' for r in runs[-4:]]})")

# Varianten = elk rooster x elke tijdstap. De plugin kiest er een in de instellingen.
rasters = g.get("rasters") or [{"id": "1km", **g["raster_stroming"]}]
varianten = [{"id": f"{r['id']}-{t}min", "stap_min": t, "dlat": r["dlat"], "dlon": r["dlon"],
              "omschrijving": f"{r.get('omschrijving', r['id'])}; elke {t} min"}
             for r in rasters for t in (g.get("tijdstappen_min") or [60])]
fijnste = min(v["stap_min"] for v in varianten)
if any(v["stap_min"] % fijnste for v in varianten):
    sys.exit("elke variant moet een veelvoud van de fijnste stap zijn")

with tempfile.TemporaryDirectory() as werk:
    bron = matroos.haal_run(run, g["grenzen"], max_u, werk, stap_min=fijnste)
log(f"bronrooster {bron['lat'].shape}, {len(bron['tijd'])} tijdstappen om de {fijnste} min")
u_eerste = bron["velu"][0]
nat = ~np.ma.getmaskarray(u_eerste) & np.isfinite(bron["lat"]) & np.isfinite(bron["lon"])

# Diagnose droogvallen in het bronrooster: snelheid precies 0 en/of sep gemaskeerd
for ti, uur in matroos.kies_uren(bron, 0, max_u)[::6]:
    uu = bron["velu"][ti]; vv = bron["velv"][ti]; ss = bron["sep"][ti]
    nul = nat & (np.ma.filled(uu, 1) == 0) & (np.ma.filled(vv, 1) == 0)
    sm = nat & np.ma.getmaskarray(ss)
    sw = np.ma.filled(ss, np.nan)[nul]
    log(f"  bron +{uur:2d}u: v=0 in {100*nul.sum()/nat.sum():.1f}%, sep gemaskeerd {100*sm.sum()/nat.sum():.1f}%, "
        f"beide {100*(nul&sm).sum()/nat.sum():.1f}%, sep op v=0-cellen {np.nanmin(sw) if np.isfinite(sw).any() else float('nan'):.2f}..{np.nanmax(sw) if np.isfinite(sw).any() else float('nan'):.2f}")

VELDEN = [{"id": "u", "schaal": 0.01, "eenheid": "m/s", "omschrijving": "stroming oostcomponent"},
          {"id": "v", "schaal": 0.01, "eenheid": "m/s", "omschrijving": "stroming noordcomponent"},
          {"id": "wl", "schaal": 0.001, "eenheid": "m", "omschrijving": "waterstand (sep); ontbreekt = droog"}]
interpolaties = {}
pakketten = []
for var in varianten:
    stappen = matroos.kies_stappen(bron, var["stap_min"], min(g["min_uren"], max_u), max_u)
    sleutel = (var["dlat"], var["dlon"])
    if sleutel not in interpolaties:
        lats, lons = doel_assen(g["grenzen"], var["dlat"], var["dlon"])
        mat, geldig = bouw_interpolatie(bron["lat"], bron["lon"], nat, lats, lons)
        interpolaties[sleutel] = (lats, lons, mat, geldig)
    lats, lons, mat, geldig = interpolaties[sleutel]
    nj, ni = len(lats), len(lons)
    log(f"[{var['id']}] {nj} x {ni} cellen, {len(stappen)} stappen om de {var['stap_min']} min, "
        f"{int(geldig.sum())} natte punten ({100 * geldig.mean():.0f}%)")

    data = np.empty((3, len(stappen), nj, ni), dtype="<i2")
    droog_pct, snel_max, wl_min, wl_max = [], 0.0, np.inf, -np.inf
    reeks = {naam: [] for naam in PUNTEN}
    for k, (ti, _) in enumerate(stappen):
        laag = np.full((3, nj, ni), np.nan)
        for f, veld in enumerate(("velu", "velv", "sep")):
            w = np.ma.filled(bron[veld][ti].astype(np.float64), np.nan)[nat]
            laag[f] = pas_toe(mat, w, (nj, ni), min_gewicht=0.5 if veld == "sep" else 0.0)
        laag[:, ~geldig] = np.nan
        droog = geldig & ~np.isfinite(laag[2])
        droog_pct.append(100 * droog.sum() / max(1, geldig.sum()))
        sp = np.hypot(laag[0], laag[1])
        if np.isfinite(sp).any():
            snel_max = max(snel_max, float(np.nanmax(sp)))
        if np.isfinite(laag[2]).any():
            wl_min, wl_max = min(wl_min, float(np.nanmin(laag[2]))), max(wl_max, float(np.nanmax(laag[2])))
        for naam, (la, lo) in PUNTEN.items():
            j, i = int(round((la - lats[0]) / (lats[1] - lats[0]))), int(round((lo - lons[0]) / (lons[1] - lons[0])))
            reeks[naam].append((laag[2, j, i], sp[j, i] * 1.9438))
        for f, schaal in enumerate((0.01, 0.01, 0.001)):
            data[f, k] = naar_int16(laag[f], schaal)

    log(f"  stroomsnelheid max {snel_max:.2f} m/s ({snel_max * 1.9438:.1f} kn); waterstand {wl_min:.2f} tot {wl_max:.2f} m; "
        f"droog {min(droog_pct):.0f}-{max(droog_pct):.0f}% van de natte punten")
    for naam, r in reeks.items():
        r = np.array(r)
        log(f"  {naam}: waterstand {np.nanmin(r[:, 0]):.2f}..{np.nanmax(r[:, 0]):.2f} m, stroom max {np.nanmax(r[:, 1]):.1f} kn"
            if np.isfinite(r[:, 1]).any() else f"  {naam}: geen data (land?)")

    naam = f"{a.gebied}-{run:%Y%m%d%H%M}-{var['id']}.bin.gz"
    grootte = schrijf_gz(os.path.join(a.uit, naam), data)
    log(f"  {naam}: {grootte / 1e6:.2f} MB, uitgepakt {data.nbytes / 1e6:.1f} MB")
    pakketten.append({
        "id": var["id"], "omschrijving": var.get("omschrijving", ""), "stap_min": var["stap_min"],
        "minuten": [m for _, m in stappen], "raster": raster_info(lats, lons),
        "bestand": naam, "bytes": grootte, "bytes_uitgepakt": int(data.nbytes),
        "sha256": sha256(os.path.join(a.uit, naam)),
    })

# De eerste variant staat ook bovenin de index, zodat lezers van versie 1 blijven werken.
eerste = pakketten[0]
index = {
    "versie": VERSIE, "gebied": a.gebied, "naam": g["naam"],
    "run": f"{run:%Y-%m-%dT%H:%MZ}",
    "uren": [m // 60 for m in eerste["minuten"]] if eerste["stap_min"] == 60 else None,
    "aangemaakt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
    "volgende_run_verwacht": f"{run + timedelta(hours=3):%Y-%m-%dT%H:%MZ}",
    "raster": eerste["raster"], "bestand": eerste["bestand"], "bytes": eerste["bytes"], "sha256": eerste["sha256"],
    "ontbreekt": ONTBREEKT,
    "velden": VELDEN,
    "varianten": pakketten,
    "bodem": f"{a.gebied}-bodem.json",
    "bodemversies": f"{a.gebied}-bodem-versies.json",
    "bron": "Rijkswaterstaat / Deltares DCSM-FM 100 m via NOOS-Matroos (open data, CC0)",
    "let_op": "Geen officieel RWS-product; niet voor navigatie gebruiken.",
}
schrijf_json(os.path.join(a.uit, f"{a.gebied}.json"), index)
log("klaar: " + ", ".join(f"{p['id']} {p['bytes'] / 1e6:.1f} MB" for p in pakketten))
