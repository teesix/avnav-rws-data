#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Probe NOOS-Matroos: which fields does the DCSM-FM 100 m source offer for a
small box in the Wadden Sea? Prints the variables of each answer, so we can
find the names for water level and bed level. Only used during development."""
import subprocess, sys, urllib.request
from datetime import datetime, timedelta, timezone

import netCDF4
import numpy as np

BASE = "https://noos.matroos.rws.nl/direct"
SOURCE = sys.argv[1] if len(sys.argv) > 1 else "dcsm7_harmonie_bf_f2w_zuno"
BOX = dict(xmin=5.10, xmax=5.30, ymin=53.25, ymax=53.35)   # Vlie / Terschelling

now = datetime.now(timezone.utc)
url = (f"{BASE}/get_anal_times.php?database=maps2d&source={SOURCE}"
       f"&tstart={(now - timedelta(days=2)):%Y%m%d%H%M}&tstop={now:%Y%m%d%H%M}")
runs = sorted(t for t in urllib.request.urlopen(url, timeout=120).read().decode().split()
              if t.isdigit() and len(t) == 12)
print("runs:", runs[-8:])
anal = runs[-1]
t0 = datetime.strptime(anal, "%Y%m%d%H%M")

def fetch(field, dest, hours=1):
    u = (f"{BASE}/get_matroos.php?source={SOURCE}&anal={anal}&from={anal}"
         f"&to={(t0 + timedelta(hours=hours)):%Y%m%d%H%M}&stridetime=12&field={field}"
         f"&format=nc&coords=WGS84&xmin={BOX['xmin']}&xmax={BOX['xmax']}"
         f"&ymin={BOX['ymin']}&ymax={BOX['ymax']}")
    subprocess.run(["curl", "-sS", "-m", "180", "-o", dest, u], check=False)
    head = open(dest, "rb").read(300)
    if not head.startswith((b"CDF", b"\x89HDF")):
        return head.decode("utf-8", "replace").strip()[:200]
    return None

for field in ["velu,velv", "sep", "waterlevel", "wl", "h", "dps", "bedlevel", "depth",
              "bathymetry", "dep", "waterdepth", "z", "zb"]:
    err = fetch(field, "/tmp/p.nc")
    if err:
        print(f"--- {field}: no NetCDF: {err!r}")
        continue
    with netCDF4.Dataset("/tmp/p.nc") as ds:
        print(f"--- {field}: OK, dims {dict((k, len(v)) for k, v in ds.dimensions.items())}")
        for k, v in ds.variables.items():
            attrs = {a: getattr(v, a) for a in v.ncattrs() if a in ("units", "long_name", "standard_name")}
            line = f"    {k} {v.dimensions} {attrs}"
            if k not in ("x", "y", "time", "atime") and v.size < 5_000_000:
                a = np.ma.masked_invalid(np.ma.asarray(v[:], dtype=float))
                if a.count():
                    line += f" min={a.min():.3f} max={a.max():.3f} masked={np.ma.count_masked(a)}/{a.size}"
            print(line)
        print("    global:", {a: getattr(ds, a) for a in ds.ncattrs()})
