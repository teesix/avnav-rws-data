// SPDX-License-Identifier: GPL-3.0-or-later
// Koppelstukken voor GitHub: bestanden uit de releases data-<gebied> en bodem-<gebied>, berichten uit
// meldingen.json op de tak main, en de verwerking starten via de workflow verwerk.yml.
// Bruikbaar vanuit elke wrapper die fetch heeft (Cloudflare Worker, Node 18+, Deno).

export function githubBron({repo, fetchOpties = () => ({})}) {
  const url = (tag, naam) => `https://github.com/${repo}/releases/download/${tag}/${naam}`;
  return {
    haal: (soort, gebied, naam, {leeftijd_s} = {}) =>
      fetch(url(`${soort}-${gebied}`, naam), fetchOpties(leeftijd_s)),
    async meldingen() {
      const r = await fetch(`https://raw.githubusercontent.com/${repo}/main/meldingen.json`, fetchOpties(300));
      if (!r.ok) return [];
      try { return (await r.json()).meldingen || []; } catch { return []; }
    },
  };
}

export function githubStarter({repo, token, workflow = "verwerk.yml", tak = "main"}) {
  return {
    async start(gebied) {
      const r = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/${workflow}/dispatches`, {
        method: "POST",
        headers: {
          "Authorization": `Bearer ${token}`, "Accept": "application/vnd.github+json",
          "User-Agent": "avnav-rws-loket", "X-GitHub-Api-Version": "2022-11-28",
        },
        body: JSON.stringify({ref: tak, inputs: {gebied}}),
      });
      if (r.status !== 204) throw new Error(`GitHub ${r.status}: ${(await r.text()).slice(0, 200)}`);
    },
  };
}
