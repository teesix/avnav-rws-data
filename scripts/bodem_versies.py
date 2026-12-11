#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Beheer van bodemversies: controleren op nieuwe vaklodingen, een kandidaat
vergelijken met de actuele bodem, en vrijgeven of afwijzen.

Alle versies staan in de release bodem-<gebied>, met een overzicht in
<gebied>-bodem-versies.json:
  {"actueel": "20261211", "vorige": "20260610",
   "kandidaat": {"versie": ..., "issue": 12, "vrijgave_na": ISO, "controle": "ok"} of null,
   "versies": [{"versie", "json", "aangemaakt", "meetjaar"}, ...]}   (nieuwste eerst)
<gebied>-bodem.json is altijd een kopie van de json van de actuele versie, voor
lezers die alleen de actuele bodem kennen. De plugin biedt actueel en vorige aan.

Opdrachten (uitvoer voor GitHub Actions gaat naar $GITHUB_OUTPUT als die bestaat):
  controle  --map M --gebied G           nieuwe metingen sinds de actuele versie?
  vergelijk --oud J --nieuw J --png P --md M   kandidaat tegen actueel; uitkomst ok/fout
  kandidaat --map M --gebied G --versie V --issue N --controle ok|fout [--dagen 7]
  vrijgeven --map M --gebied G           kandidaat wordt actueel; noemt bestanden die weg mogen
  afwijzen  --map M --gebied G           kandidaat vervalt; noemt bestanden die weg mogen
"""
import argparse, gzip, json, os, shutil, sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

BEWAAR = 3          # zoveel vrijgegeven versies blijven staan
SCHUIF_M = 0.5      # verschil dat telt als verschoven bodem
GRENS = {           # controles op een kandidaat
    "verloren_max": 0.01,         # aandeel van de oude dekking dat wegvalt
    "buiten_nieuw_max": 0.005,    # aandeel cellen dat > SCHUIF_M verschuift waar niet opnieuw gemeten is
    "mediaan_max_m": 0.30,        # systematische verschuiving in opnieuw gemeten cellen ...
    "mediaan_min_cellen": 5000,   # ... alleen getoetst bij een groot opnieuw gemeten gebied
    "extreem_max": 0.001,         # aandeel cellen met meer dan 10 m verschil
}


def nu():
    return datetime.now(timezone.utc)


def uitvoer(**kv):
    pad = os.environ.get("GITHUB_OUTPUT")
    for k, v in kv.items():
        print(f"{k}={v}")
        if pad:
            with open(pad, "a") as f:
                f.write(f"{k}={v}\n")


def lees_json(pad, standaard=None):
    if not os.path.exists(pad):
        return standaard
    with open(pad) as f:
        return json.load(f)


def schrijf(pad, data):
    with open(pad, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def versies_pad(m, g):
    return os.path.join(m, f"{g}-bodem-versies.json")


def leeg_overzicht(g):
    return {"gebied": g, "actueel": None, "vorige": None, "kandidaat": None, "versies": []}


def lees_raster(map_, meta, bestand, schaal):
    r = meta["raster"]
    a = np.frombuffer(gzip.open(os.path.join(map_, bestand)).read(), "<i2").reshape(r["nlat"], r["nlon"]).astype(float)
    a[a == -32768] = np.nan
    return a * schaal


def lees_bodem(json_pad):
    meta = lees_json(json_pad)
    m = os.path.dirname(json_pad)
    z = lees_raster(m, meta, meta["bestand"], meta["schaal"])
    jaar = None
    for e in meta.get("extra", []):
        if e["id"] == "meetjaar":
            jaar = lees_raster(m, meta, e["bestand"], e["schaal"])
    return meta, z, jaar


# ---------------------------------------------------------------- controle
def controle(a):
    from rwsdata.bodem import kaartbladen, laatste_meting
    ov = lees_json(versies_pad(a.map, a.gebied))
    if not ov or not ov.get("actueel"):
        return uitvoer(nieuw="true", reden="nog geen versiebeheer; eerste versie maken")
    if ov.get("kandidaat"):
        return uitvoer(nieuw="false", reden=f"kandidaat {ov['kandidaat']['versie']} wacht nog op vrijgave")
    huidig = lees_json(os.path.join(a.map, f"{a.gebied}-v{ov['actueel']}-bodem.json"))
    bekend = huidig.get("kaartbladen", {})
    buiten = set(huidig.get("kaartbladen_buiten", []))
    nieuw = []
    for naam in kaartbladen():
        if naam in buiten:
            continue
        if naam not in bekend:
            nieuw.append(f"{naam} (nieuw blad)")
            continue
        try:
            d = laatste_meting(naam)
        except Exception as e:
            print(f"{naam}: niet te lezen ({e})", file=sys.stderr)
            continue
        if d > bekend[naam]:
            nieuw.append(f"{naam} ({bekend[naam]} -> {d})")
    for n in nieuw:
        print("nieuw:", n, file=sys.stderr)
    uitvoer(nieuw="true" if nieuw else "false",
            reden=f"{len(nieuw)} kaartbladen met nieuwe metingen" if nieuw else "geen nieuwe metingen")


# ---------------------------------------------------------------- vergelijk
def vergelijk(a):
    oud_meta, o, jo = lees_bodem(a.oud)
    nw_meta, n, jn = lees_bodem(a.nieuw)
    fouten, regels = [], []
    if oud_meta["raster"] != nw_meta["raster"]:
        fouten.append("ander rooster dan de actuele versie")
        n = np.full_like(o, np.nan)
    fo, fn = np.isfinite(o), np.isfinite(n)
    beide = fo & fn
    d = np.where(beide, n - o, np.nan)
    verloren = (fo & ~fn).sum() / max(1, fo.sum())
    erbij = (fn & ~fo).sum() / max(1, fo.sum())
    if jo is not None and jn is not None:
        opnieuw = beide & (~np.isfinite(jo) | (jn > jo + 0.25))
    else:
        opnieuw = beide.copy()
    schuif = beide & (np.abs(np.nan_to_num(d)) > SCHUIF_M)
    buiten_nieuw = (schuif & ~opnieuw).sum() / max(1, beide.sum())
    med = float(np.nanmedian(d[opnieuw])) if opnieuw.any() else 0.0
    extreem = (beide & (np.abs(np.nan_to_num(d)) > 10)).sum() / max(1, beide.sum())
    if verloren > GRENS["verloren_max"]:
        fouten.append(f"{100 * verloren:.1f}% van de dekking valt weg (grens {100 * GRENS['verloren_max']:.0f}%)")
    if buiten_nieuw > GRENS["buiten_nieuw_max"]:
        fouten.append(f"{100 * buiten_nieuw:.2f}% van de cellen verschuift meer dan {SCHUIF_M} m waar niet opnieuw gemeten is")
    if opnieuw.sum() >= GRENS["mediaan_min_cellen"] and abs(med) > GRENS["mediaan_max_m"]:
        fouten.append(f"systematische verschuiving van {med:+.2f} m in de opnieuw gemeten cellen")
    if extreem > GRENS["extreem_max"]:
        fouten.append(f"{100 * extreem:.2f}% van de cellen verschilt meer dan 10 m")

    def pct(x):
        return f"{100 * x:.2f} %"
    regels += [
        "| Controle | Waarde |", "| --- | --- |",
        f"| Versies | {oud_meta.get('bodemversie', 'zonder versie')} → {nw_meta.get('bodemversie', '?')} |",
        f"| Dekking | {pct(fo.mean())} → {pct(fn.mean())} |",
        f"| Dekking verloren / erbij | {pct(verloren)} / {pct(erbij)} |",
        f"| Opnieuw gemeten cellen | {int(opnieuw.sum())} ({pct(opnieuw.sum() / max(1, beide.sum()))}) |",
        f"| Mediaan verschil in opnieuw gemeten cellen | {med:+.2f} m |",
        f"| Cellen > {SCHUIF_M} m verschoven (totaal) | {pct(schuif.sum() / max(1, beide.sum()))} |",
        f"| Daarvan buiten opnieuw gemeten cellen | {pct(buiten_nieuw)} |",
        f"| Cellen > 10 m verschil | {pct(extreem)} |",
        f"| Meetjaar | {oud_meta.get('meetjaar')} → {nw_meta.get('meetjaar')} |",
    ]
    if a.png:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        r = nw_meta["raster"]
        ext = [r["lon0"], r["lon0"] + r["dlon"] * (r["nlon"] - 1), r["lat0"], r["lat0"] + r["dlat"] * (r["nlat"] - 1)]
        fig, ax = plt.subplots(figsize=(14, 5.5), dpi=110)
        im = ax.imshow(d, origin="lower", extent=ext, cmap="RdBu", vmin=-2, vmax=2, aspect=1 / np.cos(np.radians(53.3)))
        verl = np.where(fo & ~fn, 1.0, np.nan)
        ax.imshow(verl, origin="lower", extent=ext, cmap="autumn", vmin=0, vmax=1, aspect=1 / np.cos(np.radians(53.3)))
        fig.colorbar(im, ax=ax, label="nieuw − actueel (m); blauw = dieper, rood = ondieper", shrink=0.8)
        ax.set_title(f"Bodem {nw_meta.get('bodemversie')} tegen {oud_meta.get('bodemversie', 'actueel')}; geel = dekking verloren")
        fig.tight_layout()
        fig.savefig(a.png)
    tekst = "\n".join(regels)
    tekst += "\n\n**Uitkomst: " + ("goed**" if not fouten else "afgekeurd**\n\n" + "\n".join(f"- {f}" for f in fouten))
    if a.md:
        with open(a.md, "w") as f:
            f.write(tekst + "\n")
    print(tekst, file=sys.stderr)
    uitvoer(controle="ok" if not fouten else "fout")


# ---------------------------------------------------------------- beheer
def bestanden_van(meta, json_naam):
    return [json_naam, meta["bestand"]] + [e["bestand"] for e in meta.get("extra", [])]


def kandidaat(a):
    pad = versies_pad(a.map, a.gebied)
    ov = lees_json(pad, leeg_overzicht(a.gebied))
    meta = lees_json(os.path.join(a.map, f"{a.gebied}-v{a.versie}-bodem.json"))
    ov["kandidaat"] = {"versie": a.versie, "issue": a.issue, "controle": a.controle,
                       "aangemaakt": meta["aangemaakt"], "meetjaar": meta["meetjaar"],
                       "vrijgave_na": (nu() + timedelta(days=a.dagen)).strftime("%Y-%m-%dT%H:%MZ")}
    ov["bijgewerkt"] = nu().strftime("%Y-%m-%dT%H:%MZ")
    schrijf(pad, ov)
    uitvoer(versie=a.versie)


def opruimlijst(ov, g, alle_namen):
    houden = {f"{g}-bodem-versies.json", f"{g}-bodem.json"}
    lijst = [v["versie"] for v in ov["versies"]]
    if ov.get("kandidaat"):
        lijst.append(ov["kandidaat"]["versie"])
    for v in lijst:
        houden.add(f"{g}-v{v}-bodem.json")
        houden.update(n for n in alle_namen if n.startswith(f"{g}-v{v}-bodem"))
    return sorted(n for n in alle_namen if n not in houden)


def vrijgeven(a):
    pad = versies_pad(a.map, a.gebied)
    ov = lees_json(pad, leeg_overzicht(a.gebied))
    k = ov.get("kandidaat")
    if not k:
        sys.exit("geen kandidaat")
    if k.get("controle") != "ok" and not a.forceer:
        sys.exit("kandidaat is door de controle afgekeurd; vrijgeven alleen met --forceer")
    ov["versies"].insert(0, {"versie": k["versie"], "json": f"{a.gebied}-v{k['versie']}-bodem.json",
                             "aangemaakt": k["aangemaakt"], "meetjaar": k["meetjaar"],
                             "vrijgegeven": nu().strftime("%Y-%m-%dT%H:%MZ")})
    ov["versies"] = ov["versies"][:BEWAAR]
    ov["vorige"] = ov.get("actueel")
    ov["actueel"] = k["versie"]
    ov["kandidaat"] = None
    ov["bijgewerkt"] = nu().strftime("%Y-%m-%dT%H:%MZ")
    schrijf(pad, ov)
    shutil.copyfile(os.path.join(a.map, f"{a.gebied}-v{k['versie']}-bodem.json"),
                    os.path.join(a.map, f"{a.gebied}-bodem.json"))
    weg = opruimlijst(ov, a.gebied, os.listdir(a.map))
    uitvoer(versie=k["versie"], vorige=ov["vorige"] or "", weg=" ".join(weg))


def afwijzen(a):
    pad = versies_pad(a.map, a.gebied)
    ov = lees_json(pad, leeg_overzicht(a.gebied))
    k = ov.get("kandidaat")
    ov["kandidaat"] = None
    ov["bijgewerkt"] = nu().strftime("%Y-%m-%dT%H:%MZ")
    schrijf(pad, ov)
    weg = opruimlijst(ov, a.gebied, os.listdir(a.map))
    uitvoer(versie=k["versie"] if k else "", weg=" ".join(weg))


p = argparse.ArgumentParser()
sub = p.add_subparsers(dest="opdracht", required=True)
for naam in ("controle", "kandidaat", "vrijgeven", "afwijzen"):
    s = sub.add_parser(naam)
    s.add_argument("--map", required=True)
    s.add_argument("--gebied", default="wadden")
    if naam == "kandidaat":
        s.add_argument("--versie", required=True)
        s.add_argument("--issue", type=int, default=0)
        s.add_argument("--controle", choices=("ok", "fout"), required=True)
        s.add_argument("--dagen", type=int, default=7)
    if naam == "vrijgeven":
        s.add_argument("--forceer", action="store_true")
s = sub.add_parser("vergelijk")
s.add_argument("--oud", required=True)
s.add_argument("--nieuw", required=True)
s.add_argument("--png")
s.add_argument("--md")
a = p.parse_args()
{"controle": controle, "vergelijk": vergelijk, "kandidaat": kandidaat,
 "vrijgeven": vrijgeven, "afwijzen": afwijzen}[a.opdracht](a)
