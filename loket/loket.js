// SPDX-License-Identifier: GPL-3.0-or-later
// Loket voor de AvNav RWS-laag (Cloudflare Worker).
//
// De plugin kent alleen dit adres. Het loket
//  - geeft de lijst met gebieden, hun status, bodemversies en berichten voor gebruikers (GET /gebieden),
//  - neemt een vraag of ververs-venster aan en start zo nodig de verwerking (POST /vraag),
//  - levert index, pakket en bodem door vanaf de GitHub-release (GET /index/<gebied>, /bestand/<gebied>/<naam>),
//  - kijkt met een cron-trigger, alleen zolang er vraag is en niet 's nachts, of Matroos een nieuwe run heeft.
//
// Bindingen: KV-namespace LOKET; geheim GITHUB_TOKEN (fijnmazig: alleen deze repo, Actions lezen+schrijven);
// variabelen REPO ("eigenaar/naam"), GEBIEDEN ("wadden"), NACHT ("23-6", lokale uren Europe/Amsterdam).

const MATROOS = "https://noos.matroos.rws.nl/direct/get_anal_times.php?database=maps2d&source=dcsm7_harmonie_bf_f2w_zuno";
const MAX_VENSTER_DAGEN = 14;
const VERWERKTIJD_MIN = 18;       // ophalen (elke 10 min, ~12 min) + verwerken, ruim genomen
const HERSTART_NA_MIN = 20;       // niet vaker dan dit een nieuwe verwerking starten
const RUN_BESCHIKBAAR_NA_MIN = 270; // een run staat ongeveer 4 uur na de run-tijd op Matroos

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

function json(data, status = 200, extra = {}) {
  return new Response(JSON.stringify(data), {
    status, headers: {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...CORS, ...extra},
  });
}

const gebieden = env => (env.GEBIEDEN || "wadden").split(",").map(s => s.trim()).filter(Boolean);
const releaseUrl = (env, tag, naam) => `https://github.com/${env.REPO}/releases/download/${tag}/${naam}`;

async function leesIndex(env, gebied) {
  const r = await fetch(releaseUrl(env, `data-${gebied}`, `${gebied}.json`), {cf: {cacheTtl: 60}});
  if (!r.ok) return null;
  try { return await r.json(); } catch { return null; }
}

// Bodemversies (actueel, vorige, kandidaat) en de automatische bodemmelding.
async function leesBodemVersies(env, gebied) {
  const r = await fetch(releaseUrl(env, `bodem-${gebied}`, `${gebied}-bodem-versies.json`), {cf: {cacheTtl: 300}});
  if (!r.ok) return null;
  try { return await r.json(); } catch { return null; }
}

// Algemene berichten uit meldingen.json in de repository (tak main).
async function leesMeldingen(env) {
  const r = await fetch(`https://raw.githubusercontent.com/${env.REPO}/main/meldingen.json`, {cf: {cacheTtl: 300}});
  if (!r.ok) return [];
  try { return (await r.json()).meldingen || []; } catch { return []; }
}

function actueleMeldingen(lijst, nu = Date.now()) {
  return lijst.filter(m => m && m.id && (!m.vanaf || Date.parse(m.vanaf) <= nu) && (!m.tot || Date.parse(m.tot) > nu));
}

async function staat(env, gebied) {
  const s = await env.LOKET.get(`staat:${gebied}`, "json");
  return s || {vraag_tot: null, gestart: null, gestart_run: null};
}
const bewaar = (env, gebied, s) => env.LOKET.put(`staat:${gebied}`, JSON.stringify(s));

function isNacht(env, d = new Date()) {
  const [van, tot] = (env.NACHT || "23-6").split("-").map(Number);
  const uur = Number(new Intl.DateTimeFormat("nl-NL", {hour: "numeric", hour12: false, timeZone: "Europe/Amsterdam"}).format(d));
  return van > tot ? (uur >= van || uur < tot) : (uur >= van && uur < tot);
}

async function nieuwsteRun() {
  const nu = new Date(), van = new Date(nu - 2 * 864e5);
  const f = d => d.toISOString().slice(0, 16).replace(/[-T:]/g, "");
  const r = await fetch(`${MATROOS}&tstart=${f(van)}&tstop=${f(nu)}`);
  if (!r.ok) throw new Error(`Matroos ${r.status}`);
  const runs = (await r.text()).split(/\s+/).filter(t => /^\d{12}$/.test(t)).sort();
  if (!runs.length) return null;
  const t = runs[runs.length - 1];
  return `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6, 8)}T${t.slice(8, 10)}:${t.slice(10, 12)}Z`;
}

async function startVerwerking(env, gebied) {
  const r = await fetch(`https://api.github.com/repos/${env.REPO}/actions/workflows/verwerk.yml/dispatches`, {
    method: "POST",
    headers: {
      "Authorization": `Bearer ${env.GITHUB_TOKEN}`, "Accept": "application/vnd.github+json",
      "User-Agent": "avnav-rws-loket", "X-GitHub-Api-Version": "2022-11-28",
    },
    body: JSON.stringify({ref: "main", inputs: {gebied}}),
  });
  if (r.status !== 204) throw new Error(`GitHub ${r.status}: ${(await r.text()).slice(0, 200)}`);
}

// Start een verwerking als er een nieuwere run is dan het gepubliceerde pakket.
async function bewaakGebied(env, gebied, {forceer = false} = {}) {
  const s = await staat(env, gebied);
  const index = await leesIndex(env, gebied);
  const nu = Date.now();
  if (s.gestart && nu - Date.parse(s.gestart) < HERSTART_NA_MIN * 6e4) return {s, index, bezig: true};
  const run = await nieuwsteRun().catch(() => null);
  const nieuwer = run && (!index || run > index.run);
  if (forceer ? !index || nieuwer : nieuwer) {
    await startVerwerking(env, gebied);
    s.gestart = new Date(nu).toISOString();
    s.gestart_run = run;
    await bewaar(env, gebied, s);
    return {s, index, bezig: true};
  }
  return {s, index, bezig: false};
}

function bodemVan(v) {
  if (!v) return null;
  return {
    actueel: v.actueel, vorige: v.vorige,
    kandidaat: v.kandidaat ? {versie: v.kandidaat.versie, json: v.kandidaat.json, vrijgave_na: v.kandidaat.vrijgave_na} : null,
    versies: (v.versies || []).map(x => ({versie: x.versie, json: x.json, meetjaar: x.meetjaar})),
    volgende_controle: v.volgende_controle || null,
  };
}

function statusVan(env, gebied, {s, index, bezig}) {
  const volgende = index ? new Date(Date.parse(index.run) + 3 * 36e5 + RUN_BESCHIKBAAR_NA_MIN * 6e4).toISOString() : null;
  return {
    gebied,
    pakket: index ? {run: index.run, aangemaakt: index.aangemaakt, naam: index.naam, bytes: index.bytes,
      varianten: (index.varianten || []).map(v => ({id: v.id, omschrijving: v.omschrijving, stap_min: v.stap_min,
        stappen: v.minuten.length, bytes: v.bytes, bytes_uitgepakt: v.bytes_uitgepakt}))} : null,
    bezig,
    klaar_verwacht: bezig && s.gestart ? new Date(Date.parse(s.gestart) + VERWERKTIJD_MIN * 6e4).toISOString() : null,
    volgende_update_verwacht: volgende,
    vraag_tot: s.vraag_tot,
  };
}

async function proxyAsset(env, tag, naam, request, ctx) {
  if (!/^[A-Za-z0-9._-]+$/.test(naam)) return json({fout: "ongeldige naam"}, 400);
  const cache = caches.default;
  const sleutel = new Request(new URL(request.url).toString());
  // Alleen bestanden met een run of versie in de naam veranderen nooit; <gebied>-bodem.json e.d. wel.
  const vast = naam.endsWith(".bin.gz") && /\d{8}/.test(naam);
  if (vast) {
    const c = await cache.match(sleutel);
    if (c) return c;
  }
  const r = await fetch(releaseUrl(env, tag, naam));
  if (!r.ok) return json({fout: "niet gevonden", naam}, 404);
  const resp = new Response(r.body, {
    headers: {
      "Content-Type": naam.endsWith(".json") ? "application/json; charset=utf-8" : "application/octet-stream",
      "Cache-Control": vast ? "public, max-age=604800, immutable" : "no-cache", ...CORS,
    },
  });
  if (vast) ctx.waitUntil(cache.put(sleutel, resp.clone()));
  return resp;
}

export default {
  async fetch(request, env, ctx) {
    if (request.method === "OPTIONS") return new Response(null, {headers: CORS});
    const url = new URL(request.url);
    const delen = url.pathname.replace(/^\/+|\/+$/g, "").split("/");
    try {
      if (delen[0] === "" || delen[0] === "gebieden") {
        const lijst = [];
        const meldingen = actueleMeldingen(await leesMeldingen(env).catch(() => []));
        for (const g of gebieden(env)) {
          const st = statusVan(env, g, {s: await staat(env, g), index: await leesIndex(env, g), bezig: false});
          const bv = await leesBodemVersies(env, g).catch(() => null);
          st.bodem = bodemVan(bv);
          if (bv && bv.melding) meldingen.push(...actueleMeldingen([bv.melding]));
          lijst.push(st);
        }
        return json({versie: 1, gebieden: lijst, meldingen, nacht: env.NACHT || "23-6"});
      }
      const gebied = delen[1];
      if (gebied && !gebieden(env).includes(gebied)) return json({fout: "onbekend gebied", gebied}, 404);
      if (delen[0] === "vraag" && request.method === "POST") {
        // body: {"tot": ISO-tijd} voor een ververs-venster; zonder "tot" = eenmalig
        let body = {};
        try { body = await request.json(); } catch { /* leeg = eenmalig */ }
        const s = await staat(env, gebied);
        const max = Date.now() + MAX_VENSTER_DAGEN * 864e5;
        const tot = body.tot ? Math.min(Date.parse(body.tot) || 0, max) : Date.now() + 36e5;
        if (!s.vraag_tot || tot > Date.parse(s.vraag_tot)) s.vraag_tot = new Date(tot).toISOString();
        await bewaar(env, gebied, s);
        const r = await bewaakGebied(env, gebied, {forceer: true});
        return json(statusVan(env, gebied, r));
      }
      if (delen[0] === "index") return proxyAsset(env, `data-${gebied}`, `${gebied}.json`, request, ctx);
      if (delen[0] === "bestand" && delen[2]) return proxyAsset(env, `data-${gebied}`, delen[2], request, ctx);
      if (delen[0] === "bodem") {
        const naam = delen[2] || `${gebied}-bodem.json`;
        return proxyAsset(env, `bodem-${gebied}`, naam, request, ctx);
      }
      return json({fout: "onbekend verzoek"}, 404);
    } catch (e) {
      return json({fout: String(e && e.message || e)}, 502);
    }
  },

  // Cron (bijv. elke 30 minuten): alleen werken als er vraag is en het geen nacht is.
  async scheduled(event, env, ctx) {
    if (isNacht(env)) return;
    for (const g of gebieden(env)) {
      const s = await staat(env, g);
      if (!s.vraag_tot || Date.parse(s.vraag_tot) < Date.now()) continue;
      ctx.waitUntil(bewaakGebied(env, g).catch(e => console.log(`bewaak ${g}: ${e}`)));
    }
  },
};
