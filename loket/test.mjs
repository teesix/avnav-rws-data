// SPDX-License-Identifier: GPL-3.0-or-later
// Test van de loket-kern met nagebootste koppelstukken, in Node 18+: node loket/test.mjs
// Laat ook zien dat de kern zonder Cloudflare draait.
import assert from "node:assert/strict";
import {maakLoket, actueleMeldingen, rondVensterAf} from "./kern.js";

const index = {run: "2026-12-10T15:00Z", aangemaakt: "2026-12-10T21:00Z", naam: "Waddenzee", bytes: 2,
  varianten: [{id: "800m-60min", omschrijving: "x", stap_min: 60, minuten: [0, 60], bytes: 2, bytes_uitgepakt: 8}]};
const versies = {actueel: "20261211", vorige: null, kandidaat: null, versies: [{versie: "20261211", json: "a.json", meetjaar: {max: 2025}}],
  volgende_controle: "2026-12-14T05:17Z", melding: {id: "bodem-wadden-20261211", tekst: "nieuw"}};
const bestanden = {
  "data/wadden.json": JSON.stringify(index),
  "data/wadden-202612101500-800m-60min.bin.gz": "BIN",
  "bodem/wadden-bodem-versies.json": JSON.stringify(versies),
  "bodem/wadden-bodem.json": "{}",
};
const gestart = [], kv = new Map(), cache = new Map();
let schrijfacties = 0;
let matroosRuns = "202612101500 202612101800";

function loket() {
  return maakLoket({
    config: {gebieden: ["wadden"], nacht: "0-0"},
    opslag: {lees: async s => kv.get(s) ?? null, schrijf: async (s, w) => { schrijfacties++; kv.set(s, structuredClone(w)); }},
    bron: {
      haal: async (soort, g, naam) => bestanden[`${soort}/${naam}`] !== undefined
        ? new Response(bestanden[`${soort}/${naam}`]) : new Response("", {status: 404}),
      meldingen: async () => [{id: "a", tekst: "storing"}, {id: "oud", tot: "2020-01-01T00:00Z"}],
    },
    starter: {start: async g => { gestart.push(g); }},
    cache: {zoek: async s => cache.get(s)?.clone() ?? null, bewaar: async (s, r) => { cache.set(s, r); }},
    fetch: async () => new Response(matroosRuns),
  });
}
const L = loket();
const vraag = (pad, opt) => L.verzoek(new Request(`https://loket.test${pad}`, opt));

// /gebieden
let r = await (await vraag("/gebieden")).json();
assert.equal(r.gebieden[0].pakket.run, "2026-12-10T15:00Z");
assert.equal(r.gebieden[0].pakket.varianten[0].stappen, 2);
assert.equal(r.gebieden[0].bodem.actueel, "20261211");
assert.deepEqual(r.meldingen.map(m => m.id), ["a", "bodem-wadden-20261211"]);

// /vraag start de verwerking als er een nieuwere run is, en niet twee keer kort na elkaar
r = await (await vraag("/vraag/wadden", {method: "POST", body: "{}"})).json();
assert.equal(r.bezig, true);
assert.deepEqual(gestart, ["wadden"]);
await vraag("/vraag/wadden", {method: "POST", body: "{}"});
assert.deepEqual(gestart, ["wadden"]);

// periodiek: binnen herstarttijd niets nieuws
await L.periodiek();
assert.deepEqual(gestart, ["wadden"]);

// bestanden doorgeven; vaste bestanden gaan in de cache, de rest niet
let b = await vraag("/bestand/wadden/wadden-202612101500-800m-60min.bin.gz");
assert.equal(await b.text(), "BIN");
assert.match(b.headers.get("Cache-Control"), /immutable/);
await new Promise(res => setTimeout(res, 0));
assert.equal(cache.size, 1);
b = await vraag("/bodem/wadden");
assert.equal(b.headers.get("Cache-Control"), "no-cache");
assert.equal(cache.size, 1);

// fouten
assert.equal((await vraag("/bestand/wadden/../geheim")).status, 404);
assert.equal((await vraag("/bestand/wadden/a%20b")).status, 400);
assert.equal((await vraag("/index/elders")).status, 404);
assert.equal((await vraag("/onzin/wadden")).status, 404);

// een stroom verzoeken met steeds iets langere vensters kost maar enkele schrijfacties
const voor = schrijfacties;
for (let i = 1; i <= 2000; i++) {
  const tot = new Date(Date.now() + i * 9 * 6e4).toISOString();  // elke keer 9 minuten verder, tot ~12,5 dag
  await vraag("/vraag/wadden", {method: "POST", body: JSON.stringify({tot})});
}
assert.ok(schrijfacties - voor <= 40, `te veel schrijfacties: ${schrijfacties - voor}`);
assert.equal(rondVensterAf(Date.parse("2026-12-12T10:05Z"), Date.parse("2026-12-12T10:00Z")), Date.parse("2026-12-12T11:00Z"));
assert.equal(rondVensterAf(Date.parse("2026-12-15T10:05Z"), Date.parse("2026-12-12T10:00Z")), Date.parse("2026-12-16T00:00Z"));

assert.equal(actueleMeldingen([{id: "x", vanaf: "2999-01-01T00:00Z"}]).length, 0);
console.log("loket-kern: alle tests geslaagd");
