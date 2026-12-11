# avnav-rws-data

Dataserver voor de RWS-laag in AvNav: stroming, waterstand en dieptelijnen voor de Waddenzee,
48 uur vooruit, uit het RWS-model DCSM-FM 100 m (NOOS-Matroos, open data) en de RWS-vaklodingen.

**Niet voor navigatie.** Geen officieel product van Rijkswaterstaat of Deltares.

## Hoe het werkt

```
tablet (AvNav-plugin) ──> loket (Cloudflare Worker) ──> GitHub Actions: verwerk.yml ──> release data-<gebied>
                              │   cron: alleen bij vraag, niet 's nachts, kijkt of Matroos een nieuwe run heeft
                              └── stuurt index en pakketten door vanaf de releases
```

- `scripts/verwerk.py`: haalt een run op bij NOOS-Matroos (al uitgesneden op de server), interpoleert stroming
  (`velu`, `velv`) en waterstand (`sep`) naar een regelmatig raster en schrijft het gebiedspakket.
- `scripts/maak_bodem.py`: maakt eenmalig de bodemkaart uit de vaklodingen (Deltares OpenEarth), m t.o.v. NAP.
- `regions/<gebied>.json`: gebiedsdefinitie (grenzen, rastermaat). Een gebied toevoegen = een nieuw bestand.
- `loket/`: de Cloudflare Worker. De plugin kent alleen het adres van het loket.

## Pakketformaat (versie 1)

`<gebied>.json` beschrijft het raster, de uren en de velden. `<gebied>-<run>.bin.gz` bevat int16 little-endian
waarden, gzip, in de volgorde [veld][uur][rij][kolom] (rij 0 = zuid, kolom 0 = west). Velden: `u`, `v`
(m/s × 100), `wl` (m × 1000). Ontbrekend = -32768. Een cel met stroming maar zonder waterstand is drooggevallen.
Bodem: `<gebied>-bodem.bin.gz`, [rij][kolom], m NAP × 100.

Waterstand uit het model ligt in de Waddenzee gemiddeld binnen enkele centimeters van NAP
(vergeleken met tien RWS-meetstations, december 2026).

## Loket plaatsen (eenmalig)

1. Cloudflare-account → Workers & Pages → KV → maak namespace `LOKET`; zet de id in `loket/wrangler.toml`.
2. GitHub → Settings → Developer settings → Fine-grained token: alleen repository `avnav-rws-data`,
   permissie *Actions: Read and write*. Bewaar hem nergens anders.
3. In `loket/`: `npx wrangler deploy`, daarna `npx wrangler secret put GITHUB_TOKEN` en de token plakken.
4. Het adres van de Worker (`https://avnav-rws-loket.<naam>.workers.dev`) vul je in bij de plugin.

## Licentie

GPL-3.0-or-later. Het ophalen en regridden is gebaseerd op
[signalk-router-data](https://github.com/marcelrv/signalk-router-data) van Marcel Verpaalen (GPL-3.0).
Data: Rijkswaterstaat / Deltares (CC0).

## Loket: kern en wrappers

Het loket is opgesplitst zodat het ook buiten Cloudflare kan draaien:

- `loket/kern.js`: alle logica (status, vraag-venster, nachtrust, nieuwe run zoeken, bestanden doorgeven, meldingen), zonder platform.
- `loket/github.js`: koppelstukken voor GitHub (bestanden uit releases, `meldingen.json`, verwerking starten via de workflow).
- `loket/cloudflare.js`: de Cloudflare Worker (KV, cache, cron). Dit is het startpunt in `wrangler.toml`.
- `loket/test.mjs`: test van de kern in Node, met nagebootste koppelstukken (`node loket/test.mjs`).

Een andere uitrol (bijvoorbeeld Node in Docker of op een Pi) schrijft alleen een eigen wrapper met opslag, cache en een periodieke taak.
