#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Ontwikkeling: maak voorbeeldplaatjes van een gebiedspakket (stroming + dieptelijnen)
zoals de plugin ze zou tekenen, om te vergelijken met WinGPS."""
import argparse, gzip, json, os, sys
from datetime import datetime, timedelta

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from scipy.interpolate import RegularGridInterpolator
from scipy.ndimage import distance_transform_edt


def vul_droog(w):
    """NaN-cellen vullen met de waarde van de dichtstbijzijnde cel met een waarde."""
    nat = np.isfinite(w)
    if nat.all():
        return w
    _, (ii, jj) = distance_transform_edt(~nat, return_indices=True)
    return w[ii, jj]

p = argparse.ArgumentParser()
p.add_argument("--map", default="uit")
p.add_argument("--gebied", default="wadden")
p.add_argument("--naar", default="voorbeeld")
p.add_argument("--uren", default="")
p.add_argument("--zoom", default="5.0,5.45,53.2,53.42", help="lon0,lon1,lat0,lat1")
p.add_argument("--diepgang", type=float, default=1.2)
a = p.parse_args()
os.makedirs(a.naar, exist_ok=True)

idx = json.load(open(os.path.join(a.map, f"{a.gebied}.json")))
r = idx["raster"]
ruw = np.frombuffer(gzip.open(os.path.join(a.map, idx["bestand"])).read(), dtype="<i2")
d = ruw.reshape(3, len(idx["uren"]), r["nlat"], r["nlon"]).astype(float)
d[d == idx["ontbreekt"]] = np.nan
u, v, wl = d[0] * 0.01, d[1] * 0.01, d[2] * 0.001
lats = r["lat0"] + r["dlat"] * np.arange(r["nlat"]); lons = r["lon0"] + r["dlon"] * np.arange(r["nlon"])

bj = os.path.join(a.map, f"{a.gebied}-bodem.json")
bodem = None
if os.path.exists(bj):
    bi = json.load(open(bj)); br = bi["raster"]
    b = np.frombuffer(gzip.open(os.path.join(a.map, bi["bestand"])).read(), dtype="<i2").reshape(br["nlat"], br["nlon"]).astype(float)
    b[b == bi["ontbreekt"]] = np.nan
    bodem = b * 0.01
    blats = br["lat0"] + br["dlat"] * np.arange(br["nlat"]); blons = br["lon0"] + br["dlon"] * np.arange(br["nlon"])

if bodem is not None:
    # zee = cellen die in de run ooit stroming hebben; naar het bodemraster (dichtstbijzijnde cel)
    zee = np.isfinite(u).any(axis=0)
    ib = np.clip(np.rint((blats - lats[0]) / (lats[1] - lats[0])).astype(int), 0, len(lats) - 1)
    jb = np.clip(np.rint((blons - lons[0]) / (lons[1] - lons[0])).astype(int), 0, len(lons) - 1)
    zee_b = zee[np.ix_(ib, jb)]
    # Smalle gaten in de bodem langs dijken en havens (vaklodingen stoppen net voor de kust):
    # tot 3 cellen (ongeveer 600 m) vullen met de dichtstbijzijnde gemeten bodem.
    gat = np.isnan(bodem)
    afst, (bi_, bj_) = distance_transform_edt(gat, return_indices=True)
    bodem = np.where(gat & (afst <= 3), bodem[bi_, bj_], bodem)

run = datetime.strptime(idx["run"], "%Y-%m-%dT%H:%MZ")
uren = [int(x) for x in a.uren.split(",")] if a.uren else list(range(0, len(idx["uren"]), 6))
lon0, lon1, lat0, lat1 = [float(x) for x in a.zoom.split(",")]
asp = 1 / np.cos(np.radians((lat0 + lat1) / 2))
for k in uren:
    fig, ax = plt.subplots(figsize=(12, 12 * (lat1 - lat0) * asp / (lon1 - lon0) + 0.6), dpi=110)
    ax.set_facecolor("#e8f4f8")
    if bodem is not None:
        # waterstand naar het bodemraster. Droge cellen (en land) krijgen de waterstand van de
        # dichtstbijzijnde natte cel, zodat het wateroppervlak doorloopt over de droge plaat.
        # Eerder kregen ze het gemiddelde van het hele gebied; dat gaf sprongen en open lijnen.
        w = vul_droog(wl[k])
        f = RegularGridInterpolator((lats, lons), w, bounds_error=False, fill_value=None)
        BL, BG = np.meshgrid(blats, blons, indexing="ij")
        wlb = f(np.column_stack([BL.ravel(), BG.ravel()])).reshape(BL.shape)
        diepte = wlb - bodem
        # Gat in de bodem (vaklodingen meten niet op land): is het daar in het model ook land,
        # of is de modelcel nu droog, dan telt het als droog, zodat de lijnen langs kust en eilanden sluiten.
        droog_b = np.isnan(wl[k])[np.ix_(ib, jb)]
        diepte[np.isnan(bodem) & (~zee_b | droog_b)] = -9.0
        ax.contourf(blons, blats, np.where(diepte < 0, 1, np.nan), levels=[0, 2], colors=["#d9ecc4"])
        for lev, col in [(0, "#c8a032"), (a.diepgang, "#e02020"), (2, "#20c0d0"), (5, "#2050e0")]:
            cs = ax.contour(blons, blats, diepte, levels=[lev], colors=[col], linewidths=1.6)
            ax.clabel(cs, fmt=lambda x: f"{int(x)}:{int(round((x % 1) * 10))}", fontsize=8)
    LG, LT = np.meshgrid(lons, lats)
    sel = (LG >= lon0) & (LG <= lon1) & (LT >= lat0) & (LT <= lat1) & np.isfinite(u[k])
    kn = np.hypot(u[k], v[k]) * 1.9438
    ax.quiver(LG[sel], LT[sel], u[k][sel], v[k][sel] / asp, color="#109030", scale=25, width=0.0025)
    for x, y, s in zip(LG[sel], LT[sel], kn[sel]):
        if s >= 0.1:
            ax.text(x + 0.004, y + 0.002, f"{s:.1f}".replace(".", ","), fontsize=7, color="#0a6020")
    ax.set_xlim(lon0, lon1); ax.set_ylim(lat0, lat1); ax.set_aspect(asp)
    t = run + timedelta(hours=idx["uren"][k])
    ax.set_title(f"{idx['naam']}: run {idx['run']}, +{idx['uren'][k]} u = {t:%d-%m %H:%M} UTC "
                 f"({(t + timedelta(hours=1)):%H:%M} NL). Stroom kn, lijnen 0:0 / {a.diepgang:.1f} / 2:0 / 5:0 m")
    fig.tight_layout()
    fig.savefig(os.path.join(a.naar, f"{a.gebied}_{lon0:.2f}_{t:%Y%m%d_%H%M}UTC.png"))
    plt.close(fig)
    print("plaatje", t, file=sys.stderr)
