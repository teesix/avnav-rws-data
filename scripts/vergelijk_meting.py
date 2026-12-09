#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Ontwikkeling: vergelijk de waterstand uit het pakket met gemeten waterstanden
(RWS WaterWebservices, WATHTE in cm t.o.v. NAP) om het referentievlak te bepalen."""
import gzip, json, os, sys, urllib.request
from datetime import datetime, timedelta, timezone
import numpy as np

API = "https://ddapi20-waterwebservices.rijkswaterstaat.nl"
MAP = sys.argv[1] if len(sys.argv) > 1 else "uit"
GEBIED = "wadden"


def post(pad, body):
    req = urllib.request.Request(API + pad, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


idx = json.load(open(os.path.join(MAP, f"{GEBIED}.json")))
r = idx["raster"]; g = dict(min_lat=r["lat0"], min_lon=r["lon0"],
                             max_lat=r["lat0"] + r["dlat"] * (r["nlat"] - 1), max_lon=r["lon0"] + r["dlon"] * (r["nlon"] - 1))
d = np.frombuffer(gzip.open(os.path.join(MAP, idx["bestand"])).read(), dtype="<i2").reshape(3, len(idx["uren"]), r["nlat"], r["nlon"]).astype(float)
d[d == idx["ontbreekt"]] = np.nan
wl = d[2] * 0.001
run = datetime.strptime(idx["run"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)

cat = post("/METADATASERVICES/OphalenCatalogus", {"CatalogusFilter": {"Grootheden": True, "Compartimenten": True}})
locs = {l["Code"]: l for l in cat.get("LocatieLijst", [])}
print(f"catalogus: {len(locs)} locaties", file=sys.stderr)
kand = [l for l in locs.values() if g["min_lat"] <= l.get("Lat", 0) <= g["max_lat"] and g["min_lon"] <= l.get("Lon", 0) <= g["max_lon"]]
# alleen locaties met WATHTE in OW
heeft = set()
for m in cat.get("AquoMetadataLocatieLijst", []):
    heeft.add(m.get("Locatie_MessageID"))
amd = {a["AquoMetadata_MessageID"]: a for a in cat.get("AquoMetadataLijst", [])}
wathte_ids = {a["AquoMetadata_MessageID"] for a in amd.values()
              if a.get("Grootheid", {}).get("Code") == "WATHTE" and a.get("Compartiment", {}).get("Code") == "OW"}
loc_wathte = {m["Locatie_MessageID"] for m in cat.get("AquoMetadataLocatieLijst", []) if m.get("AquoMetaData_MessageID") in wathte_ids}
kand = [l for l in kand if l.get("Locatie_MessageID") in loc_wathte] or kand
print("kandidaten:", [l["Code"] for l in kand][:40], file=sys.stderr)

t1 = min(datetime.now(timezone.utc), run + timedelta(hours=idx["uren"][-1]))
verschillen = []
for l in kand[:25]:
    j = int(round((l["Lat"] - r["lat0"]) / r["dlat"])); i = int(round((l["Lon"] - r["lon0"]) / r["dlon"]))
    # dichtstbijzijnde natte cel binnen 2 cellen
    best = None
    for dj in range(-2, 3):
        for di in range(-2, 3):
            jj, ii = j + dj, i + di
            if 0 <= jj < r["nlat"] and 0 <= ii < r["nlon"] and np.isfinite(wl[:, jj, ii]).sum() > 3:
                if best is None or abs(dj) + abs(di) < best[0]:
                    best = (abs(dj) + abs(di), jj, ii)
    if best is None:
        continue
    try:
        res = post("/ONLINEWAARNEMINGENSERVICES/OphalenWaarnemingen", {
            "Locatie": {"Code": l["Code"]},
            "AquoPlusWaarnemingMetadata": {"AquoMetadata": {"Compartiment": {"Code": "OW"}, "Grootheid": {"Code": "WATHTE"}}},
            "Periode": {"Begindatumtijd": run.strftime("%Y-%m-%dT%H:%M:%S.000+00:00"),
                        "Einddatumtijd": t1.strftime("%Y-%m-%dT%H:%M:%S.000+00:00")}})
    except Exception as e:
        print(f"  {l['Code']}: {e}", file=sys.stderr); continue
    meet = {}
    for w in res.get("WaarnemingenLijst", []):
        for m in w.get("MetingenLijst", []):
            t = datetime.fromisoformat(m["Tijdstip"]).astimezone(timezone.utc)
            val = m.get("Meetwaarde", {}).get("Waarde_Numeriek")
            if val is not None and abs(val) < 1000 and t.minute == 0:
                meet[t] = val / 100.0
    paren = []
    for k, u in enumerate(idx["uren"]):
        t = run + timedelta(hours=u)
        if t in meet and np.isfinite(wl[k, best[1], best[2]]):
            paren.append((meet[t], wl[k, best[1], best[2]]))
    if len(paren) >= 3:
        mt, md = np.array(paren).T
        verschillen.append(np.mean(md - mt))
        print(f"  {l['Code']:35s} {len(paren):2d} uur: model - meting gemiddeld {np.mean(md - mt):+.2f} m, "
              f"spreiding {np.std(md - mt):.2f} m (meting {mt.min():+.2f}..{mt.max():+.2f} m NAP)", file=sys.stderr)
if verschillen:
    print(f"GEMIDDELD model - meting (NAP): {np.mean(verschillen):+.3f} m over {len(verschillen)} stations", file=sys.stderr)
