#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Maak een bodemversie van een gebied uit de vaklodingen.

Bestanden krijgen de versie in de naam (<gebied>-v<versie>-bodem*.bin.gz en
<gebied>-v<versie>-bodem.json), zodat oude versies naast nieuwe kunnen bestaan. Welke versie actueel is,
regelt scripts/bodem_versies.py."""
import argparse, os, shutil, sys
from datetime import datetime, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rwsdata import laad_gebied
from rwsdata.bodem import maak_bodem
from rwsdata.pakket import naar_int16, raster_info, schrijf_gz, schrijf_json, sha256
from rwsdata.raster import doel_assen

p = argparse.ArgumentParser()
p.add_argument("--gebied", default="wadden")
p.add_argument("--uit", default="uit")
p.add_argument("--versie", default=datetime.now(timezone.utc).strftime("%Y%m%d"), help="standaard de datum van vandaag")
a = p.parse_args()
os.makedirs(a.uit, exist_ok=True)
g = laad_gebied(a.gebied)
lats, lons = doel_assen(g["grenzen"], g["raster_bodem"]["dlat"], g["raster_bodem"]["dlon"])
print(f"doelraster {len(lats)} x {len(lons)}, versie {a.versie}", file=sys.stderr)
bodem, ondiepst, jaar, bladen, buiten, overgeslagen = maak_bodem(g["grenzen"], lats, lons)
ok = np.isfinite(bodem)
print(f"{len(bladen)} kaartbladen ({len(overgeslagen)} overgeslagen), {100 * ok.mean():.0f}% van de cellen gevuld, "
      f"bodem {np.nanmin(bodem):.1f} tot {np.nanmax(bodem):.1f} m NAP, "
      f"meetjaar {np.nanmin(jaar):.0f}-{np.nanmax(jaar):.0f} (mediaan {np.nanmedian(jaar):.0f})", file=sys.stderr)
voor = f"{a.gebied}-v{a.versie}-bodem"
naam = f"{voor}.bin.gz"
grootte = schrijf_gz(os.path.join(a.uit, naam), naar_int16(bodem, 0.01))
extra = []
for veld, arr, schaal, eenheid, oms in [
        ("ondiepst", ondiepst, 0.01, "m NAP", "hoogste (ondiepste) meting in de cel"),
        ("meetjaar", jaar, 1.0, "jaar", "gemiddeld meetjaar van de metingen in de cel")]:
    b = f"{voor}-{veld}.bin.gz"
    extra.append({"id": veld, "bestand": b, "schaal": schaal, "eenheid": eenheid, "omschrijving": oms,
                  "bytes": schrijf_gz(os.path.join(a.uit, b), naar_int16(arr, schaal)),
                  "sha256": sha256(os.path.join(a.uit, b))})
schrijf_json(os.path.join(a.uit, f"{voor}.json"), {
    "versie": 1, "bodemversie": a.versie, "gebied": a.gebied, "bestand": naam, "bytes": grootte,
    "sha256": sha256(os.path.join(a.uit, naam)),
    "raster": raster_info(lats, lons), "schaal": 0.01, "eenheid": "m NAP", "ontbreekt": -32768,
    "omschrijving": "gemiddelde bodem per cel uit alle 20 m-punten",
    "extra": extra,
    "meetjaar": {"min": int(np.nanmin(jaar)), "max": int(np.nanmax(jaar)), "mediaan": int(np.nanmedian(jaar))},
    "dekking": round(float(ok.mean()), 4),
    "kaartbladen": bladen, "kaartbladen_buiten": sorted(buiten), "kaartbladen_overgeslagen": sorted(overgeslagen),
    "aangemaakt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
    "bron": "Rijkswaterstaat vaklodingen via Deltares OpenEarth (opendap.deltares.nl)",
})
print(f"{naam}: {grootte / 1e6:.2f} MB; extra: {[(e['id'], round(e['bytes'] / 1e6, 2)) for e in extra]}", file=sys.stderr)
