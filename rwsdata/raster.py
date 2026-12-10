# SPDX-License-Identifier: GPL-3.0-or-later
"""Regelmatige doelrasters en interpolatie vanaf het kromlijnige modelrooster.

De interpolatie (Delaunay over natte cellen, alleen driehoeken tussen buren in
het bronrooster, terugval op de dichtstbijzijnde natte cel) is overgenomen uit
generate_dcsm_gribs.py van signalk-router-data (c) 2026 Marcel Verpaalen,
GPL-3.0-or-later: https://github.com/marcelrv/signalk-router-data
"""
import numpy as np
from scipy.sparse import csr_matrix
from scipy.spatial import Delaunay, cKDTree

KM_PER_DEG_LAT = 110.57


def doel_assen(grenzen: dict, dlat: float, dlon: float):
    ni = int(round((grenzen["max_lon"] - grenzen["min_lon"]) / dlon)) + 1
    nj = int(round((grenzen["max_lat"] - grenzen["min_lat"]) / dlat)) + 1
    return grenzen["min_lat"] + dlat * np.arange(nj), grenzen["min_lon"] + dlon * np.arange(ni)


def _projecteer(lon, lat, lat0):
    kx = KM_PER_DEG_LAT * np.cos(np.radians(lat0))
    return np.column_stack([np.asarray(lon) * kx, np.asarray(lat) * KM_PER_DEG_LAT])


def bouw_interpolatie(lat2d, lon2d, nat, lats, lons):
    """Ijle matrix (n_doel x n_nat) en masker van geldige doelpunten."""
    rows, cols = np.nonzero(nat)
    lat0 = float(np.mean(lats))
    src = _projecteer(lon2d[nat], lat2d[nat], lat0)
    lon_g, lat_g = np.meshgrid(lons, lats)
    tgt = _projecteer(lon_g.ravel(), lat_g.ravel(), lat0)
    n_t, n_s = tgt.shape[0], src.shape[0]

    tri = Delaunay(src)
    simp = tri.simplices
    r, c = rows[simp], cols[simp]
    ok = ((np.abs(r[:, [0, 0, 1]] - r[:, [1, 2, 2]]) <= 1).all(axis=1)
          & (np.abs(c[:, [0, 0, 1]] - c[:, [1, 2, 2]]) <= 1).all(axis=1))
    s = tri.find_simplex(tgt)
    in_tri = s >= 0
    in_tri[in_tri] = ok[s[in_tri]]
    idx_t = np.nonzero(in_tri)[0]
    st = s[idx_t]
    T = tri.transform[st]
    b = np.einsum("nij,nj->ni", T[:, :2, :], tgt[idx_t] - T[:, 2, :])
    w = np.clip(np.column_stack([b, 1.0 - b.sum(axis=1)]), 0.0, 1.0)
    w /= w.sum(axis=1, keepdims=True)

    dx = abs(lons[1] - lons[0]) * KM_PER_DEG_LAT * np.cos(np.radians(lat0))
    dy = abs(lats[1] - lats[0]) * KM_PER_DEG_LAT
    rest = np.nonzero(~in_tri)[0]
    d, nn = cKDTree(src).query(tgt[rest], distance_upper_bound=0.5 * float(np.hypot(dx, dy)))
    near = np.isfinite(d)
    idx_n = rest[near]
    mat = csr_matrix(
        (np.concatenate([w.ravel(), np.ones(idx_n.size)]),
         (np.concatenate([np.repeat(idx_t, 3), idx_n]),
          np.concatenate([simp[st].ravel(), nn[near]]))),
        shape=(n_t, n_s))
    geldig = np.zeros(n_t, dtype=bool)
    geldig[idx_t] = True
    geldig[idx_n] = True
    return mat, geldig.reshape(lat_g.shape)


def pas_toe(mat, waarden, vorm, min_gewicht=0.5):
    """Interpoleer waarden van de natte cellen; NaN telt niet mee. Een doelpunt
    waarvan minder dan min_gewicht van het gewicht een waarde heeft, wordt NaN
    (bijvoorbeeld drooggevallen plaat voor de waterstand)."""
    ok = np.isfinite(waarden)
    som = mat @ np.where(ok, waarden, 0.0)
    gew = mat @ ok.astype(np.float64)
    tot = np.asarray(mat.sum(axis=1)).ravel()
    with np.errstate(invalid="ignore", divide="ignore"):
        uit = som / gew
    uit[(tot <= 0) | (gew < min_gewicht * tot)] = np.nan
    return uit.reshape(vorm)
