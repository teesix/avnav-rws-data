#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Test het loket van buitenaf (alleen GET, start niets). Alleen voor ontwikkeling.
Adres via de omgevingsvariabele LOKET of als argument."""
import hashlib, json, os, sys, urllib.request

LOKET = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("LOKET", "https://avnav-rws-loket.paulsadds.workers.dev")).rstrip("/")


def haal(pad):
    req = urllib.request.Request(LOKET + pad, headers={"User-Agent": "avnav-rws-probe"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


st, h, b = haal("/gebieden")
print("/gebieden", st)
g = json.loads(b)
print(json.dumps(g, ensure_ascii=False, indent=1)[:3000])
st, h, b = haal("/index/wadden")
print("/index/wadden", st, len(b), "bytes")
idx = json.loads(b)
v = min(idx["varianten"], key=lambda x: x["bytes"])
st, h, b = haal(f"/bestand/wadden/{v['bestand']}")
ok = hashlib.sha256(b).hexdigest() == v.get("sha256") if v.get("sha256") else "geen sha256 in index"
print(f"/bestand {v['bestand']}", st, len(b), "bytes, cache:", h.get("Cache-Control"), "sha256 klopt:", ok)
st, h, b = haal(f"/bestand/wadden/{v['bestand']}")
print("tweede keer", st, "cf-cache-status:", h.get("cf-cache-status") or h.get("CF-Cache-Status"))
st, h, b = haal("/bodem/wadden/wadden-bodem-versies.json")
print("/bodem versies", st, b[:300])
st, h, b = haal("/bodem/wadden")
print("/bodem/wadden", st, len(b), "bytes")
for pad in ("/index/elders", "/onzin/wadden", "/bestand/wadden/a%20b"):
    print(pad, haal(pad)[0])
