// SPDX-License-Identifier: GPL-3.0-or-later
// Kern van het loket: alle logica, zonder platform. Een wrapper (Cloudflare, Node, ...) levert de
// koppelstukken en zet verzoeken en de periodieke taak door. Het contract met de plugin is:
//   GET  /gebieden                     status, varianten, bodemversies, meldingen
//   POST /vraag/<gebied>               vraag of ververs-venster {"tot": ISO}; start zo nodig de verwerking
//   GET  /index/<gebied>               index van het nieuwste pakket
//   GET  /bestand/<gebied>/<naam>      pakketbestand
//   GET  /bodem/<gebied>[/<naam>]      bodem (json van de actuele versie, of een bestand)
//
// Koppelstukken (k):
//   k.config   {gebieden: ["wadden"], nacht: "23-6"}
//   k.opslag   {lees(sleutel) -> object|null, schrijf(sleutel, object)}
//   k.bron     {haal(soort, gebied, naam, {leeftijd_s}) -> Response; soort = "data" | "bodem";
//               meldingen() -> [melding, ...]}
//   k.starter  {start(gebied)}                     start de verwerking van de nieuwste run
//   k.cache    {zoek(sleutel) -> Response|null, bewaar(sleutel, Response)}   optioneel
//   k.achtergrond(promise)                         optioneel; laat werk na het antwoord doorlopen
//   k.log(...)                                     optioneel
//   k.fetch                                        optioneel; standaard de globale fetch (voor Matroos).
//                                                  Laat de wrapper het antwoord enkele minuten cachen,
//                                                  zodat een stroom verzoeken Matroos niet belast.

export const MATROOS = "https://noos.matroos.rws.nl/direct/get_anal_times.php?database=maps2d&source=dcsm7_harmonie_bf_f2w_zuno";
export const MAX_VENSTER_DAGEN = 14;
export const VERWERKTIJD_MIN = 18;         // ophalen (elke 10 min, ~12 min) + verwerken, ruim genomen
export const HERSTART_NA_MIN = 20;         // niet vaker dan dit een nieuwe verwerking starten
export const RUN_BESCHIKBAAR_NA_MIN = 270; // een run staat ongeveer 4 uur na de run-tijd op Matroos

// Begrenzing van schrijfacties (gratis KV: 1.000 per dag). Het vraagvenster wordt afgerond: tot 24 uur
// vooruit op hele uren, verder op hele dagen (UTC). Alleen een echte verlenging wordt opgeslagen, dus
// ook een stroom verzoeken kost hooguit enkele tientallen schrijfacties per dag.
export function rondVensterAf(tot, nu = Date.now()) {
  const uur = 36e5, dag = 864e5;
  return tot - nu <= dag ? Math.ceil(tot / uur) * uur : Math.ceil(tot / dag) * dag;
}

export const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

export function json(data, status = 200, extra = {}) {
  return new Response(JSON.stringify(data), {
    status, headers: {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...CORS, ...extra},
  });
}

export function actueleMeldingen(lijst, nu = Date.now()) {
  return (lijst || []).filter(m => m && m.id && (!m.vanaf || Date.parse(m.vanaf) <= nu) && (!m.tot || Date.parse(m.tot) > nu));
}

export function isNacht(nacht = "23-6", d = new Date()) {
  const [van, tot] = nacht.split("-").map(Number);
  const uur = Number(new Intl.DateTimeFormat("nl-NL", {hour: "numeric", hour12: false, timeZone: "Europe/Amsterdam"}).format(d));
  return van > tot ? (uur >= van || uur < tot) : (uur >= van && uur < tot);
}

export function bodemVan(v) {
  if (!v) return null;
  return {
    actueel: v.actueel, vorige: v.vorige,
    kandidaat: v.kandidaat ? {versie: v.kandidaat.versie, json: v.kandidaat.json, vrijgave_na: v.kandidaat.vrijgave_na} : null,
    versies: (v.versies || []).map(x => ({versie: x.versie, json: x.json, meetjaar: x.meetjaar})),
    volgende_controle: v.volgende_controle || null,
  };
}

export function maakLoket(k) {
  const gebieden = k.config.gebieden;
  const nacht = k.config.nacht || "23-6";
  const haalFetch = k.fetch || ((...a) => fetch(...a));
  const log = k.log || (() => {});
  const achtergrond = k.achtergrond || (p => { p.catch(e => log(String(e))); });

  async function leesJson(soort, gebied, naam, leeftijd_s) {
    const r = await k.bron.haal(soort, gebied, naam, {leeftijd_s});
    if (!r.ok) return null;
    try { return await r.json(); } catch { return null; }
  }
  const leesIndex = g => leesJson("data", g, `${g}.json`, 60);
  const leesBodemVersies = g => leesJson("bodem", g, `${g}-bodem-versies.json`, 300);

  async function staat(g) {
    return (await k.opslag.lees(`staat:${g}`)) || {vraag_tot: null, gestart: null, gestart_run: null};
  }
  const bewaar = (g, s) => k.opslag.schrijf(`staat:${g}`, s);

  async function nieuwsteRun() {
    // Afgerond op 5 minuten, zodat de URL (en dus de cache van de wrapper) 5 minuten gelijk blijft.
    const nu = new Date(Math.floor(Date.now() / 3e5) * 3e5), van = new Date(nu - 2 * 864e5);
    const f = d => d.toISOString().slice(0, 16).replace(/[-T:]/g, "");
    const r = await haalFetch(`${MATROOS}&tstart=${f(van)}&tstop=${f(nu)}`);
    if (!r.ok) throw new Error(`Matroos ${r.status}`);
    const runs = (await r.text()).split(/\s+/).filter(t => /^\d{12}$/.test(t)).sort();
    if (!runs.length) return null;
    const t = runs[runs.length - 1];
    return `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6, 8)}T${t.slice(8, 10)}:${t.slice(10, 12)}Z`;
  }

  // Start een verwerking als er een nieuwere run is dan het gepubliceerde pakket.
  async function bewaakGebied(g, {forceer = false} = {}) {
    const s = await staat(g);
    const index = await leesIndex(g);
    const nu = Date.now();
    if (s.gestart && nu - Date.parse(s.gestart) < HERSTART_NA_MIN * 6e4) return {s, index, bezig: true};
    const run = await nieuwsteRun().catch(() => null);
    const nieuwer = run && (!index || run > index.run);
    if (forceer ? !index || nieuwer : nieuwer) {
      await k.starter.start(g);
      s.gestart = new Date(nu).toISOString();
      s.gestart_run = run;
      await bewaar(g, s);
      return {s, index, bezig: true};
    }
    return {s, index, bezig: false};
  }

  function statusVan(g, {s, index, bezig}) {
    const volgende = index ? new Date(Date.parse(index.run) + 3 * 36e5 + RUN_BESCHIKBAAR_NA_MIN * 6e4).toISOString() : null;
    return {
      gebied: g,
      pakket: index ? {run: index.run, aangemaakt: index.aangemaakt, naam: index.naam, bytes: index.bytes,
        varianten: (index.varianten || []).map(v => ({id: v.id, omschrijving: v.omschrijving, stap_min: v.stap_min,
          stappen: v.minuten.length, bytes: v.bytes, bytes_uitgepakt: v.bytes_uitgepakt}))} : null,
      bezig,
      klaar_verwacht: bezig && s.gestart ? new Date(Date.parse(s.gestart) + VERWERKTIJD_MIN * 6e4).toISOString() : null,
      volgende_update_verwacht: volgende,
      vraag_tot: s.vraag_tot,
    };
  }

  async function geefDoor(soort, g, naam, request) {
    if (!/^[A-Za-z0-9._-]+$/.test(naam)) return json({fout: "ongeldige naam"}, 400);
    // Alleen bestanden met een run of versie in de naam veranderen nooit; <gebied>-bodem.json e.d. wel.
    const vast = naam.endsWith(".bin.gz") && /\d{8}/.test(naam);
    const sleutel = new URL(request.url).toString();
    if (vast && k.cache) {
      const c = await k.cache.zoek(sleutel);
      if (c) return c;
    }
    const r = await k.bron.haal(soort, g, naam, {});
    if (!r.ok) return json({fout: "niet gevonden", naam}, 404);
    const resp = new Response(r.body, {
      headers: {
        "Content-Type": naam.endsWith(".json") ? "application/json; charset=utf-8" : "application/octet-stream",
        "Cache-Control": vast ? "public, max-age=604800, immutable" : "no-cache", ...CORS,
      },
    });
    if (vast && k.cache) achtergrond(k.cache.bewaar(sleutel, resp.clone()));
    return resp;
  }

  async function verzoek(request) {
    if (request.method === "OPTIONS") return new Response(null, {headers: CORS});
    const url = new URL(request.url);
    const delen = url.pathname.replace(/^\/+|\/+$/g, "").split("/");
    try {
      if (delen[0] === "" || delen[0] === "gebieden") {
        const lijst = [];
        const meldingen = actueleMeldingen(await k.bron.meldingen().catch(() => []));
        for (const g of gebieden) {
          const st = statusVan(g, {s: await staat(g), index: await leesIndex(g), bezig: false});
          const bv = await leesBodemVersies(g).catch(() => null);
          st.bodem = bodemVan(bv);
          if (bv && bv.melding) meldingen.push(...actueleMeldingen([bv.melding]));
          lijst.push(st);
        }
        return json({versie: 1, gebieden: lijst, meldingen, nacht});
      }
      const g = delen[1];
      if (g && !gebieden.includes(g)) return json({fout: "onbekend gebied", gebied: g}, 404);
      if (delen[0] === "vraag" && request.method === "POST") {
        // body: {"tot": ISO-tijd} voor een ververs-venster; zonder "tot" = eenmalig
        let body = {};
        try { body = await request.json(); } catch { /* leeg = eenmalig */ }
        const s = await staat(g);
        const max = Date.now() + MAX_VENSTER_DAGEN * 864e5;
        const gevraagd = body.tot ? Math.min(Date.parse(body.tot) || 0, max) : Date.now() + 36e5;
        const tot = rondVensterAf(gevraagd);
        if (!s.vraag_tot || tot > Date.parse(s.vraag_tot)) {
          s.vraag_tot = new Date(tot).toISOString();
          await bewaar(g, s);
        }
        return json(statusVan(g, await bewaakGebied(g, {forceer: true})));
      }
      if (delen[0] === "index") return geefDoor("data", g, `${g}.json`, request);
      if (delen[0] === "bestand" && delen[2]) return geefDoor("data", g, delen[2], request);
      if (delen[0] === "bodem") return geefDoor("bodem", g, delen[2] || `${g}-bodem.json`, request);
      return json({fout: "onbekend verzoek"}, 404);
    } catch (e) {
      return json({fout: String(e && e.message || e)}, 502);
    }
  }

  // Periodiek (bijv. elke 30 minuten): alleen werken als er vraag is en het geen nacht is.
  async function periodiek() {
    if (isNacht(nacht)) return;
    const taken = [];
    for (const g of gebieden) {
      const s = await staat(g);
      if (!s.vraag_tot || Date.parse(s.vraag_tot) < Date.now()) continue;
      taken.push(bewaakGebied(g).catch(e => log(`bewaak ${g}: ${e}`)));
    }
    await Promise.all(taken);
  }

  return {verzoek, periodiek};
}
