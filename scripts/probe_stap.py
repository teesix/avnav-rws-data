#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Welke tijdstappen levert Matroos voor DCSM-FM bij verschillende stridetime?
Alleen voor ontwikkeling."""
import subprocess, urllib.request
from datetime import datetime, timedelta, timezone

import netCDF4
import numpy as np

BASE = "https://noos.matroos.rws.nl/direct"
SRC = "dcsm7_harmonie_bf_f2w_zuno"
now = datetime.now(timezone.utc)
url = (f"{BASE}/get_anal_times.php?database=maps2d&source={SRC}"
       f"&tstart={(now - timedelta(days=2)):%Y%m%d%H%M}&tstop={now:%Y%m%d%H%M}")
anal = sorted(t for t in urllib.request.urlopen(url, timeout=120).read().decode().split()
              if t.isdigit() and len(t) == 12)[-1]
t0 = datetime.strptime(anal, "%Y%m%d%H%M")
print("run", anal)
for stride in (1, 2, 3, 6, 12):
    u = (f"{BASE}/get_matroos.php?source={SRC}&anal={anal}&from={anal}"
         f"&to={(t0 + timedelta(hours=3)):%Y%m%d%H%M}&stridetime={stride}&field=sep"
         f"&format=nc&coords=WGS84&xmin=5.10&xmax=5.30&ymin=53.25&ymax=53.35")
    subprocess.run(["curl", "-sS", "-m", "180", "-o", "p.nc", u], check=False)
    try:
        with netCDF4.Dataset("p.nc") as ds:
            t = np.asarray(ds["time"][:], dtype=float)
            print(f"stride {stride}: {len(t)} stappen, eenheid {ds['time'].units}, verschil {np.unique(np.diff(t))}")
    except Exception as e:
        print(f"stride {stride}: fout {e}: {open('p.nc','rb').read(200)!r}")
