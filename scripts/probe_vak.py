#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Ontwikkeling: structuur van de vaklodingen-catalogus en een tegel."""
import netCDF4, numpy as np
B = "https://opendap.deltares.nl/thredds/dodsC/opendap/rijkswaterstaat/vaklodingen/"
with netCDF4.Dataset(B + "catalog.nc") as ds:
    for k, v in ds.variables.items():
        print(k, v.dimensions, v.shape, {a: getattr(v, a) for a in v.ncattrs()[:4]})
    names = [ "".join(c.decode() for c in row if c) if row.dtype.kind == "S" else str(row) for row in ds["urlPath"][:]] if "urlPath" in ds.variables else []
    print(names[:5], len(names))
    for k in ds.variables:
        if k.startswith("projectionCoverage") or k.startswith("geospatialCoverage"):
            print(k, np.asarray(ds[k][:5]))
with netCDF4.Dataset(B + "vaklodingenKB116_4544.nc") as ds:
    print({k: (v.dimensions, v.shape) for k, v in ds.variables.items()})
    print({a: getattr(ds, a) for a in ds.ncattrs()})
    t = ds["time"]; print(t.units, t[:])
    z = ds["z"]; print({a: getattr(z, a) for a in z.ncattrs()})
