#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Ontwikkeling: maak een lengte/breedte-raster als kaart (Mercator), om de RWS-laag
in WinGPS en AvNav op dezelfde plek te kunnen leggen.

Uitvoer per detailniveau:
  <naam>.png  transparante PNG (lijnen, labels, stippen op de stromingscellen)
  <naam>.kap  BSB/KAP 3.0 met witte achtergrond (WinGPS: via DKW Manager, BSB installeren)
  <naam>.txt  ijkpunten (pixel x, y -> breedte, lengte) voor handmatig kalibreren
"""
import argparse, json, math, os, struct

from PIL import Image, ImageDraw, ImageFont

p = argparse.ArgumentParser()
p.add_argument("--gebied", default="wadden")
p.add_argument("--naar", default="raster")
p.add_argument("--lijn", type=float, default=1.0, help="afstand rasterlijnen in boogminuten")
p.add_argument("--label", type=float, default=5.0, help="labels om de zoveel boogminuten")
p.add_argument("--px", type=int, default=60, help="pixels per boogminuut lengte")
p.add_argument("--cellen", action="store_true", help="stippen op de middens van de stromingscellen")
p.add_argument("--naam", default=None)
a = p.parse_args()

hier = os.path.dirname(os.path.abspath(__file__))
g = json.load(open(os.path.join(hier, "..", "regions", f"{a.gebied}.json")))
gr = g["grenzen"]
# rand op hele lijnafstanden
stap = a.lijn / 60
lat0 = math.floor(gr["min_lat"] / stap) * stap; lat1 = math.ceil(gr["max_lat"] / stap) * stap
lon0 = math.floor(gr["min_lon"] / stap) * stap; lon1 = math.ceil(gr["max_lon"] / stap) * stap

def merc(lat):
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))

k = a.px * 60 * 180 / math.pi          # pixels per radiaal lengte
W = round((lon1 - lon0) * a.px * 60)
H = round((merc(lat1) - merc(lat0)) * k)
def xy(lat, lon):
    return (lon - lon0) * a.px * 60, (merc(lat1) - merc(lat)) * k

# kleurindex: 0 transparant/wit, 1 lijn, 2 label-lijn, 3 cel, 4 tekst
KLEUR = {1: (90, 90, 90), 2: (200, 0, 160), 3: (230, 60, 0), 4: (120, 0, 100)}
img = Image.new("P", (W, H), 0)
img.putpalette([255, 255, 255] + sum((list(KLEUR[i]) for i in range(1, 5)), []) + [0] * (256 - 5) * 3)
d = ImageDraw.Draw(img)
try:
    font = ImageFont.truetype("DejaVuSans.ttf", max(11, a.px // 4))
except OSError:
    font = ImageFont.load_default()

def is_label(waarde_min):
    r = waarde_min / a.label
    return abs(r - round(r)) < 1e-6

def fmt(gr_, as_):
    m = round(gr_ * 60)
    return f"{m // 60}°{m % 60:02d}'{as_}"

n_lat = round((lat1 - lat0) / stap); n_lon = round((lon1 - lon0) / stap)
for i in range(n_lat + 1):
    lat = lat0 + i * stap; y = round(xy(lat, lon0)[1])
    lab = is_label(lat * 60)
    d.line([(0, y), (W, y)], fill=2 if lab else 1, width=2 if lab else 1)
for j in range(n_lon + 1):
    lon = lon0 + j * stap; x = round(xy(lat0, lon)[0])
    lab = is_label(lon * 60)
    d.line([(x, 0), (x, H)], fill=2 if lab else 1, width=2 if lab else 1)
if a.cellen:
    # zelfde assen als rwsdata.raster.doel_assen
    rs = g["raster_stroming"]; r = max(1, a.px // 25)
    lats = [gr["min_lat"] + rs["dlat"] * i for i in range(round((gr["max_lat"] - gr["min_lat"]) / rs["dlat"]) + 1)]
    lons = [gr["min_lon"] + rs["dlon"] * i for i in range(round((gr["max_lon"] - gr["min_lon"]) / rs["dlon"]) + 1)]
    for la_ in lats:
        for lo_ in lons:
            x, y = xy(la_, lo_)
            d.ellipse([x - r, y - r, x + r, y + r], fill=3)
# labels op de kruisingen van de labellijnen
for i in range(n_lat + 1):
    lat = lat0 + i * stap
    if not is_label(lat * 60): continue
    for j in range(n_lon + 1):
        lon = lon0 + j * stap
        if not is_label(lon * 60): continue
        x, y = xy(lat, lon)
        d.text((x + 4, y + 3), f"{fmt(lat, 'N')}\n{fmt(lon, 'E')}", fill=4, font=font)

naam = a.naam or f"{a.gebied}-raster-{a.lijn:g}min"
os.makedirs(a.naar, exist_ok=True)
basis = os.path.join(a.naar, naam)
png = img.copy(); png.info["transparency"] = 0
png.save(basis + ".png", transparency=0, optimize=True)

# ijkpunten: hoeken en midden, op exacte rasterkruisingen
ref = []
for lat in (lat0, (lat0 + lat1) / 2, lat1):
    for lon in (lon0, (lon0 + lon1) / 2, lon1):
        lat_r = round(lat / stap) * stap; lon_r = round(lon / stap) * stap
        x, y = xy(lat_r, lon_r)
        ref.append((round(x), round(y), lat_r, lon_r))
with open(basis + ".txt", "w") as f:
    f.write(f"{naam}: {W} x {H} px, Mercator, WGS84. Lijnen om de {a.lijn:g}', labels om de {a.label:g}'.\n")
    f.write("pixel_x pixel_y breedte lengte\n")
    for x, y, la_, lo_ in ref:
        f.write(f"{x} {y} {la_:.6f} {lo_:.6f}\n")

# ---- BSB/KAP 3.0 schrijven ----
def bsb_int(n):
    """Rijnummer: big-endian, 7 bits per byte, hoogste bit = 'er volgt meer'."""
    b = [n & 0x7F]; n >>= 7
    while n:
        b.append((n & 0x7F) | 0x80); n >>= 7
    return bytes(reversed(b))

def bsb_run(kleur, lengte, diepte):
    dec = 7 - diepte; mx = (1 << dec) - 1; n = lengte - 1
    def enc(nb, pix):
        if nb > mx:
            out = enc(nb >> 7, pix | 0x80)
            return out + bytes([(nb & 0x7F) | (pix & 0x80)])
        return bytes([pix | nb])
    return enc(n, kleur << dec)

diepte = 3                          # kleuren 1..7 (0 is in BSB niet toegestaan)
data = img.tobytes()
schaal = round((a.px and (1852 * math.cos(math.radians((lat0 + lat1) / 2)) / a.px)) / 0.0001)
kop = [
    "! Lengte/breedte-raster, gemaakt door avnav-rws-data (GPL-3.0). Niet voor navigatie.",
    "VER/3.0",
    f"BSB/NA={naam},NU=1,RA={W},{H},DU=254",
    f"KNP/SC={schaal},GD=WGS84,PR=MERCATOR,PP={(lat0 + lat1) / 2:.6f},PI=UNKNOWN,SP=UNKNOWN,SK=0.0,TA=90.0,UN=METERS,SD=UNKNOWN",
    "KNQ/P1=UNKNOWN,P2=UNKNOWN,P3=NOT_APPLICABLE,P4=NOT_APPLICABLE,GD=WGS84,RM=POLYNOMIAL,GC=NOT_APPLICABLE",
    "CED/SE=1,RE=1,ED=" + "01/01/2026",
    "OST/1",
]
pal = [(255, 255, 255)] + [KLEUR[i] for i in range(1, 5)]
for i, c in enumerate(pal, start=1):
    kop.append(f"RGB/{i},{c[0]},{c[1]},{c[2]}")
for n, (x, y, la_, lo_) in enumerate(ref, start=1):
    kop.append(f"REF/{n},{x},{y},{la_:.6f},{lo_:.6f}")
for n, (la_, lo_) in enumerate([(lat1, lon0), (lat1, lon1), (lat0, lon1), (lat0, lon0)], start=1):
    kop.append(f"PLY/{n},{la_:.6f},{lo_:.6f}")
kop.append("DTM/0.0,0.0")
with open(basis + ".kap", "wb") as f:
    f.write(("\r\n".join(kop) + "\r\n").encode("ascii"))
    f.write(b"\x1a\x00" + bytes([diepte]))
    rijen = []
    for y in range(H):
        rijen.append(f.tell())
        rij = data[y * W:(y + 1) * W]
        uit = bytearray(bsb_int(y + 1))
        x = 0
        while x < W:
            c = rij[x]; e = x + 1
            while e < W and rij[e] == c: e += 1
            uit += bsb_run(c + 1, e - x, diepte)   # index +1: BSB begint bij 1
            x = e
        uit.append(0)
        f.write(uit)
    tabel = f.tell()
    for o in rijen:
        f.write(struct.pack(">I", o))
    f.write(struct.pack(">I", tabel))
print(f"{basis}: {W}x{H} px, schaal 1:{schaal}")
