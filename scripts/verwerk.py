#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verwerk de nieuwste (of een opgegeven) DCSM-FM-run tot een gebiedspakket."""
import argparse, os, sys, tempfile
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rwsdata import laad_gebied, matroos
from rwsdata.pakket import ONTBREEKT, VERSIE, naar_int16, raster_info, schrijf_gz, schrijf_json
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

with tempfile.TemporaryDirectory() as werk:
    bron = matroos.haal_run(run, g["grenzen"], max_u, werk)
uren = matroos.kies_uren(bron, min(g["min_uren"], max_u), max_u)
log(f"uren +{uren[0][1]}..+{uren[-1][1]} ({len(uren)} stappen); bronrooster {bron['lat'].shape}")

lats, lons = doel_assen(g["grenzen"], g["raster_stroming"]["dlat"], g["raster_stroming"]["dlon"])
nj, ni = len(lats), len(lons)
u0 = bron["velu"][uren[0][0]]
nat = ~np.ma.getmaskarray(u0) & np.isfinite(bron["lat"]) & np.isfinite(bron["lon"])
mat, geldig = bouw_interpolatie(bron["lat"], bron["lon"], nat, lats, lons)
log(f"doelraster {nj} x {ni}, {int(geldig.sum())} natte punten ({100 * geldig.mean():.0f}%)")

# Diagnose droogvallen in het bronrooster: snelheid precies 0 en/of sep gemaskeerd
for ti, uur in uren[::6]:
    uu = bron["velu"][ti]; vv = bron["velv"][ti]; ss = bron["sep"][ti]
    nul = nat & (np.ma.filled(uu, 1) == 0) & (np.ma.filled(vv, 1) == 0)
    sm = nat & np.ma.getmaskarray(ss)
    sw = np.ma.filled(ss, np.nan)[nul]
    log(f"  bron +{uur:2d}u: v=0 in {100*nul.sum()/nat.sum():.1f}%, sep gemaskeerd {100*sm.sum()/nat.sum():.1f}%, "
        f"beide {100*(nul&sm).sum()/nat.sum():.1f}%, sep op v=0-cellen {np.nanmin(sw) if np.isfinite(sw).any() else float('nan'):.2f}..{np.nanmax(sw) if np.isfinite(sw).any() else float('nan'):.2f}")

stapel = np.full((3, len(uren), nj, ni), np.nan)
droog_pct = []
for k, (ti, uur) in enumerate(uren):
    for f, veld in enumerate(("velu", "velv", "sep")):
        w = np.ma.filled(bron[veld][ti].astype(np.float64), np.nan)[nat]
        stapel[f, k] = pas_toe(mat, w, (nj, ni), min_gewicht=0.5 if veld == "sep" else 0.0)
    stapel[:2, k][:, ~geldig] = np.nan
    stapel[2, k][~geldig] = np.nan
    droog = geldig & ~np.isfinite(stapel[2, k])
    droog_pct.append(100 * droog.sum() / max(1, geldig.sum()))

snelheid = np.hypot(stapel[0], stapel[1])
log(f"stroomsnelheid max {np.nanmax(snelheid):.2f} m/s ({np.nanmax(snelheid) * 1.9438:.1f} kn); "
    f"waterstand {np.nanmin(stapel[2]):.2f} tot {np.nanmax(stapel[2]):.2f} m; "
    f"droog {min(droog_pct):.0f}-{max(droog_pct):.0f}% van de natte punten")
for naam, (la, lo) in PUNTEN.items():
    j, i = int(round((la - lats[0]) / (lats[1] - lats[0]))), int(round((lo - lons[0]) / (lons[1] - lons[0])))
    wl = stapel[2, :, j, i]
    sp = snelheid[:, j, i] * 1.9438
    log(f"  {naam}: waterstand {np.nanmin(wl):.2f}..{np.nanmax(wl):.2f} m, stroom max {np.nanmax(sp):.1f} kn" if np.isfinite(sp).any() else f"  {naam}: geen data (land?)")

data = np.stack([naar_int16(stapel[0], 0.01), naar_int16(stapel[1], 0.01), naar_int16(stapel[2], 0.001)])
naam = f"{a.gebied}-{run:%Y%m%d%H%M}.bin.gz"
grootte = schrijf_gz(os.path.join(a.uit, naam), data)
index = {
    "versie": VERSIE, "gebied": a.gebied, "naam": g["naam"],
    "run": f"{run:%Y-%m-%dT%H:%MZ}",
    "uren": [u for _, u in uren],
    "aangemaakt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
    "volgende_run_verwacht": f"{run + timedelta(hours=3):%Y-%m-%dT%H:%MZ}",
    "raster": raster_info(lats, lons),
    "bestand": naam, "bytes": grootte, "ontbreekt": ONTBREEKT,
    "velden": [{"id": "u", "schaal": 0.01, "eenheid": "m/s", "omschrijving": "stroming oostcomponent"},
               {"id": "v", "schaal": 0.01, "eenheid": "m/s", "omschrijving": "stroming noordcomponent"},
               {"id": "wl", "schaal": 0.001, "eenheid": "m", "omschrijving": "waterstand (sep); ontbreekt = droog"}],
    "bodem": f"{a.gebied}-bodem.json",
    "bron": "Rijkswaterstaat / Deltares DCSM-FM 100 m via NOOS-Matroos (open data, CC0)",
    "let_op": "Geen officieel RWS-product; niet voor navigatie gebruiken.",
}
schrijf_json(os.path.join(a.uit, f"{a.gebied}.json"), index)
log(f"{naam}: {grootte / 1e6:.2f} MB")
