#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Maak de bodemkaart van een gebied uit de vaklodingen (eenmalig, of bij nieuwe lodingen)."""
import argparse, os, sys
from datetime import datetime, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rwsdata import laad_gebied
from rwsdata.bodem import maak_bodem
from rwsdata.pakket import naar_int16, raster_info, schrijf_gz, schrijf_json
from rwsdata.raster import doel_assen

p = argparse.ArgumentParser()
p.add_argument("--gebied", default="wadden")
p.add_argument("--uit", default="uit")
a = p.parse_args()
os.makedirs(a.uit, exist_ok=True)
g = laad_gebied(a.gebied)
lats, lons = doel_assen(g["grenzen"], g["raster_bodem"]["dlat"], g["raster_bodem"]["dlon"])
print(f"doelraster {len(lats)} x {len(lons)}", file=sys.stderr)
bodem, ondiepst, jaar, bladen = maak_bodem(g["grenzen"], lats, lons)
ok = np.isfinite(bodem)
print(f"{len(bladen)} kaartbladen, {100 * ok.mean():.0f}% van de cellen gevuld, "
      f"bodem {np.nanmin(bodem):.1f} tot {np.nanmax(bodem):.1f} m NAP, "
      f"meetjaar {np.nanmin(jaar):.0f}-{np.nanmax(jaar):.0f} (mediaan {np.nanmedian(jaar):.0f})", file=sys.stderr)
naam = f"{a.gebied}-bodem.bin.gz"
grootte = schrijf_gz(os.path.join(a.uit, naam), naar_int16(bodem, 0.01))
extra = []
for veld, arr, schaal, eenheid, oms in [
        ("ondiepst", ondiepst, 0.01, "m NAP", "hoogste (ondiepste) meting in de cel"),
        ("meetjaar", jaar, 1.0, "jaar", "gemiddeld meetjaar van de metingen in de cel")]:
    b = f"{a.gebied}-bodem-{veld}.bin.gz"
    extra.append({"id": veld, "bestand": b, "schaal": schaal, "eenheid": eenheid, "omschrijving": oms,
                  "bytes": schrijf_gz(os.path.join(a.uit, b), naar_int16(arr, schaal))})
schrijf_json(os.path.join(a.uit, f"{a.gebied}-bodem.json"), {
    "versie": 1, "gebied": a.gebied, "bestand": naam, "bytes": grootte,
    "raster": raster_info(lats, lons), "schaal": 0.01, "eenheid": "m NAP", "ontbreekt": -32768,
    "omschrijving": "gemiddelde bodem per cel uit alle 20 m-punten",
    "extra": extra,
    "meetjaar": {"min": int(np.nanmin(jaar)), "max": int(np.nanmax(jaar)), "mediaan": int(np.nanmedian(jaar))},
    "aangemaakt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
    "bron": "Rijkswaterstaat vaklodingen via Deltares OpenEarth (opendap.deltares.nl)",
})
print(f"{naam}: {grootte / 1e6:.2f} MB; extra: {[(e['id'], round(e['bytes'] / 1e6, 2)) for e in extra]}", file=sys.stderr)
