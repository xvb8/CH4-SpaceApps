// Loads the analog datasets.
//
// Only real, parsed data is loaded; nothing is generated or placeholder.
//
//   data/earth_sites.json   { sites:   [{ id, name, country, lat, lon, description, values: { <criterion>: <raw value|null> } }] }
//   data/earth_grid.json    OPTIONAL, { columns: ["lat","lon", <criteria...>], points: [[lat, lon, v1, ...], ...] }
//                           (absent until a real Earth grid is built; the app then ranks the named sites only)
//   data/mars_regions.json  { regions: [{ name, lat, lon, description, values: { <criterion>: <raw value|null> } }] }
//   data/mars_grid.json     OPTIONAL dense Mars grid from tools/build_mars_grid.py
//
// Criterion ids are listed in js/criteria.js. Values are in each criterion's native unit.

import { CRITERIA, CRITERIA_IDS, VALUE_KEYS, inCoverage } from "./criteria.js";

/**
 * Null out any criterion whose Earth dataset does not cover (lat, lon). The
 * scoring engine skips nulls so the criterion is dropped from the weighted
 * sum at that location, instead of being treated as a confident zero.
 */
function maskByEarthCoverage(values, lat, lon) {
  const out = { ...values };
  for (const c of CRITERIA) {
    if (!inCoverage(c, "earth", lat, lon)) for (const p of c.scoring) out[p.key] = out[c.id] = null;
  }
  return out;
}

async function getJSON(path) {
  // Self-contained builds (tools/build_snowflake.mjs) embed each file as
  // <script type="application/json" data-src="<path>"> so no network is needed.
  const embedded = document.querySelector(`script[type="application/json"][data-src="${path}"]`);
  if (embedded) return JSON.parse(embedded.textContent);
  const res = await fetch(path);
  if (!res.ok) throw new Error(`Failed to load ${path} (${res.status})`);
  return res.json();
}

export async function loadData() {
  const [sitesFile, gridFile, marsFile, marsGridFile, coastFile] = await Promise.all([
    getJSON("data/earth_sites.json"),
    getJSON("data/earth_grid.json").catch(() => null),
    getJSON("data/mars_regions.json"),
    // Optional: dense Mars grid from tools/build_mars_grid.py. Without it the site
    // falls back to blending the named Mars regions.
    getJSON("data/mars_grid.json").catch(() => null),
    // Optional: land outlines for the offline Earth globe (tools/generate_coastlines.mjs).
    getJSON("data/earth_coastlines.json").catch(() => null),
  ]);

  const sites = sitesFile.sites.map((s) => ({
    ...s,
    kind: "site",
    values: maskByEarthCoverage(s.values, s.lat, s.lon),
  }));

  const col = Object.fromEntries((gridFile?.columns ?? []).map((c, i) => [c, i]));
  const grid = (gridFile?.points ?? []).map((p, i) => {
    const lat = p[col.lat], lon = p[col.lon];
    const raw = Object.fromEntries(VALUE_KEYS.map((k) => [k, col[k] == null ? null : p[col[k]]]));
    return {
      id: `grid-${i}`,
      kind: "grid",
      name: `Grid cell ${lat.toFixed(1)}°, ${lon.toFixed(1)}°`,
      lat,
      lon,
      values: maskByEarthCoverage(raw, lat, lon),
    };
  });

  return {
    sites,
    grid,
    marsRegions: marsFile.regions,
    marsGrid: marsGridFile
      ? { ...marsGridFile, col: Object.fromEntries(marsGridFile.columns.map((c, i) => [c, i])) }
      : null,
    coastlines: coastFile ? coastFile.rings : null,
    gridStep: gridFile?.step_deg ?? null,
  };
}
