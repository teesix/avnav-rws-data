#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Ontwikkeling: lengte/breedte-raster als GPX (tracks per lijn, waypoints op de labelkruisingen).
Een GPX ligt in WinGPS en AvNav als laag boven elke kaart, dus zonder achtergrond."""
import argparse, json, math, os

p = argparse.ArgumentParser()
p.add_argument("--gebied", default="wadden")
p.add_argument("--naar", default="raster")
p.add_argument("--lijn", type=float, default=1.0, help="boogminuten tussen de lijnen")
p.add_argument("--label", type=float, default=5.0, help="waypoints om de zoveel boogminuten")
a = p.parse_args()
g = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "regions", f"{a.gebied}.json")))["grenzen"]
s = a.lijn / 60
lat0 = math.floor(g["min_lat"] / s) * s; lat1 = math.ceil(g["max_lat"] / s) * s
lon0 = math.floor(g["min_lon"] / s) * s; lon1 = math.ceil(g["max_lon"] / s) * s
def dm(x, h):
    m = round(x * 60); return f"{m // 60}°{m % 60:02d}'{h}"
uit = ['<?xml version="1.0" encoding="UTF-8"?>',
       '<gpx version="1.1" creator="avnav-rws-data" xmlns="http://www.topografix.com/GPX/1/1">']
nlat = round((lat1 - lat0) / s); nlon = round((lon1 - lon0) / s)
def lab(x): r = x * 60 / a.label; return abs(r - round(r)) < 1e-6
for i in range(nlat + 1):
    for j in range(nlon + 1):
        la, lo = lat0 + i * s, lon0 + j * s
        if lab(la) and lab(lo):
            uit.append(f'<wpt lat="{la:.6f}" lon="{lo:.6f}"><name>{dm(la, "N")} {dm(lo, "E")}</name></wpt>')
for i in range(nlat + 1):
    la = lat0 + i * s
    uit.append(f'<trk><name>{dm(la, "N")}</name><trkseg><trkpt lat="{la:.6f}" lon="{lon0:.6f}"/><trkpt lat="{la:.6f}" lon="{lon1:.6f}"/></trkseg></trk>')
for j in range(nlon + 1):
    lo = lon0 + j * s
    uit.append(f'<trk><name>{dm(lo, "E")}</name><trkseg><trkpt lat="{lat0:.6f}" lon="{lo:.6f}"/><trkpt lat="{lat1:.6f}" lon="{lo:.6f}"/></trkseg></trk>')
uit.append("</gpx>")
os.makedirs(a.naar, exist_ok=True)
pad = os.path.join(a.naar, f"{a.gebied}-raster-{a.lijn:g}min.gpx")
open(pad, "w", encoding="utf-8").write("\n".join(uit) + "\n")
print(pad, nlat + 1 + nlon + 1, "lijnen")
