// SPDX-License-Identifier: GPL-3.0-or-later
// Wrapper voor Cloudflare Workers. De logica staat in kern.js; hier alleen de koppeling met KV,
// de Cloudflare-cache, de cron-trigger en GitHub (github.js).
//
// Bindingen: KV-namespace LOKET; geheim GITHUB_TOKEN (fijnmazig: alleen deze repo, Actions lezen+schrijven);
// variabelen REPO ("eigenaar/naam"), GEBIEDEN ("wadden"), NACHT ("23-6", lokale uren Europe/Amsterdam).
import {maakLoket} from "./kern.js";
import {githubBron, githubStarter} from "./github.js";

function loket(env, ctx) {
  return maakLoket({
    config: {gebieden: (env.GEBIEDEN || "wadden").split(",").map(s => s.trim()).filter(Boolean), nacht: env.NACHT || "23-6"},
    opslag: {
      lees: sleutel => env.LOKET.get(sleutel, "json"),
      schrijf: (sleutel, waarde) => env.LOKET.put(sleutel, JSON.stringify(waarde)),
    },
    bron: githubBron({repo: env.REPO, fetchOpties: s => (s ? {cf: {cacheTtl: s}} : {})}),
    starter: githubStarter({repo: env.REPO, token: env.GITHUB_TOKEN}),
    cache: {
      zoek: sleutel => caches.default.match(new Request(sleutel)),
      bewaar: (sleutel, resp) => caches.default.put(new Request(sleutel), resp),
    },
    achtergrond: p => ctx.waitUntil(p),
    log: (...a) => console.log(...a),
    // Matroos-runlijst 5 minuten in de Cloudflare-cache: veel verzoeken, hooguit één vraag per 5 min aan Matroos.
    fetch: (url, opties = {}) => fetch(url, {...opties, cf: {cacheTtl: 300, cacheEverything: true}}),
  });
}

export default {
  fetch: (request, env, ctx) => loket(env, ctx).verzoek(request),
  scheduled: (event, env, ctx) => ctx.waitUntil(loket(env, ctx).periodiek()),
};
