// Scoring engine: a JS port of site_weights.py, applied to Earth analog search,
// with the per-criterion similarity rules from the project's Criteria settings.
//
//   s_ik    = rule_k(e_ik, m_k)                       similarity of location i to the Mars target on criterion k
//   Rules (same as analog_scoring.py):
//             basic            smaller ÷ larger; if either value is 0 or negative: 1 ÷ (1 + |e − m|)
//             basicLog         basic on log10(value + 1) (sizes spanning orders of magnitude)
//             gap              1 ÷ (1 + |e − m| ÷ scale)
//             fraction         max(0, 1 − |e − m|)
//             match            0.5 if the same, 0 if not (present = value ≥ 0.5 on the 0-1 site data)
//             basicOrFraction  fraction if both values are 0-1, otherwise basic
//   s̄_k     = (1/N) Σ_i s_ik                         mean similarity of criterion k
//   v_k     = sqrt[(1/N) Σ_i (s_ik - s̄_k)^2]         discriminating power (population std)
//   w_k     = f_k·v_k / Σ_j f_j·v_j                  normalized weight (f_k = user importance slider)
//   total_i = Σ_k w_k·s_ik / Σ_k w_k                 weighted average (Gower) over the criteria with data
//
// Missing values (null / undefined) are skipped for that pair, never scored as 0.

const DEG = Math.PI / 180;

/** Great-circle angular distance in radians. */
export function angularDistance(lat1, lon1, lat2, lon2) {
  const a =
    Math.sin(((lat2 - lat1) * DEG) / 2) ** 2 +
    Math.cos(lat1 * DEG) * Math.cos(lat2 * DEG) * Math.sin(((lon2 - lon1) * DEG) / 2) ** 2;
  return 2 * Math.asin(Math.min(1, Math.sqrt(a)));
}

/**
 * Estimate the criterion profile at a Mars coordinate by inverse-distance
 * weighting the nearest anchor regions. For each criterion the weight sum is
 * renormalized over neighbors that have a value, so a missing (null) anchor
 * never gets substituted with zero.
 */
/**
 * Similarity of one criterion between a location's values and the Mars target: the mean of its
 * scored parts (criterion.scoring) that have a value on both sides; null if none do. A criterion
 * with a single part is just similarity(rule, e, m).
 */
export function criterionSimilarity(c, values, target) {
  let sum = 0, n = 0;
  for (const part of c.scoring) {
    const s = similarity(part.rule, values[part.key], target[part.key]);
    if (s != null) { sum += s; n++; }
  }
  return n ? sum / n : null;
}

export function marsProfileAt(lat, lon, regions, criteriaIds, nearest = 4) {
  const ranked = regions
    .map((r) => ({ r, d: angularDistance(lat, lon, r.lat, r.lon) }))
    .sort((a, b) => a.d - b.d)
    .slice(0, nearest);
  if (ranked[0].d < 1e-4) return { values: { ...ranked[0].r.values }, neighbors: ranked };
  const w = ranked.map(({ d }) => 1 / d ** 2);
  const values = {};
  for (const k of criteriaIds) {
    let num = 0, den = 0;
    ranked.forEach(({ r }, i) => {
      const v = r.values[k];
      if (v == null || Number.isNaN(v)) return;
      num += w[i] * v;
      den += w[i];
    });
    values[k] = den ? num / den : null;
  }
  return { values, neighbors: ranked };
}

/**
 * Raw criterion values of the cell of the dense Mars grid (data/mars_grid.json,
 * tools/build_mars_grid.py) that contains (lat, lon), or null if no grid is loaded.
 * Cells are row-major from the south-west corner, so the lookup is arithmetic.
 * Missing data stays null: nothing is blended in from other places.
 */
export function marsGridProfileAt(grid, lat, lon, criteriaIds) {
  if (!grid) return null;
  const step = grid.step_deg;
  const nlon = ((((lon + 180) % 360) + 360) % 360) - 180;
  const row = Math.min(grid.nlat - 1, Math.max(0, Math.floor((lat + 90) / step)));
  const col = Math.min(grid.nlon - 1, Math.max(0, Math.floor((nlon + 180) / step)));
  const p = grid.points[row * grid.nlon + col];
  if (!p) return null;
  const values = {};
  for (const k of criteriaIds) values[k] = grid.col[k] == null ? null : p[grid.col[k]] ?? null;
  return values;
}

const basic = (e, m) => (e <= 0 || m <= 0 ? 1 / (1 + Math.abs(e - m)) : Math.min(e, m) / Math.max(e, m));
const fraction = (e, m) => Math.max(0, 1 - Math.abs(e - m));
const PRESENT_AT = 0.5;

/** Similarity (0-1) of an Earth value to a Mars value under one criterion's rule; null if either is missing. */
export function similarity(rule, e, m) {
  if (e == null || m == null || Number.isNaN(e) || Number.isNaN(m)) return null;
  switch (rule.type) {
    case "basic": return basic(e, m);
    case "basicLog": return e < 0 || m < 0 ? null : basic(Math.log10(e + 1), Math.log10(m + 1));
    case "gap": return 1 / (1 + Math.abs(e - m) / rule.scale);
    case "fraction": return fraction(e, m);
    case "match": return (e >= PRESENT_AT) === (m >= PRESENT_AT) ? 0.5 : 0;
    case "basicOrFraction": return e >= 0 && e <= 1 && m >= 0 && m <= 1 ? fraction(e, m) : basic(e, m);
    default: throw new Error(`Unknown scoring rule: ${rule.type}`);
  }
}

export function criterionMeans(S, K) {
  const sum = new Array(K).fill(0), n = new Array(K).fill(0);
  for (const s of S) for (let k = 0; k < K; k++) if (s[k] != null) { sum[k] += s[k]; n[k]++; }
  return sum.map((x, k) => (n[k] ? x / n[k] : 0));
}

export function criterionSpread(S, means) {
  const K = means.length;
  const sum = new Array(K).fill(0), n = new Array(K).fill(0);
  for (const s of S) for (let k = 0; k < K; k++) if (s[k] != null) { sum[k] += (s[k] - means[k]) ** 2; n[k]++; }
  return sum.map((x, k) => (n[k] ? Math.sqrt(x / n[k]) : 0));
}

export function missionWeights(fidelity, spread) {
  const products = fidelity.map((f, k) => f * spread[k]);
  const total = products.reduce((a, b) => a + b, 0);
  if (total === 0) {
    // Every weighted criterion has zero spread: fall back to plain importance weights.
    const fsum = fidelity.reduce((a, b) => a + b, 0);
    if (fsum === 0) throw new Error("All importance values are zero; weights are undefined.");
    return fidelity.map((f) => f / fsum);
  }
  return products.map((p) => p / total);
}

/**
 * Score every location against the Mars target using weights derived from the
 * same population of locations. This is the "unfrozen" path used when there is
 * no external weight source (e.g. unit tests and legacy callers).
 * @param {Array<{values: Object}>} locations  named sites and grid points
 * @param {Object} target   criterion -> Mars value
 * @param {number[]} importance  slider values in criteria order
 * @param {Array<{id: string, rule: Object}>} criteria  criterion definitions (js/criteria.js)
 */
export function scoreLocations(locations, target, importance, criteria) {
  const K = criteria.length;
  const S = locations.map((loc) => criteria.map((c) => criterionSimilarity(c, loc.values, target)));
  const means = criterionMeans(S, K);
  const spread = criterionSpread(S, means);
  const weights = missionWeights(importance, spread);
  const scored = buildScored(locations, S, criteria, weights);
  return { scored, means, spread, weights };
}

/**
 * Score every location using pre-computed (frozen) weights. Used by the UI
 * so that the heatmap, ranking table, and the search's top-K all agree:
 * analog-search.js freezes weights from a sample, then the UI scores the full
 * population with those same weights.
 * @param {Array<{values: Object}>} locations
 * @param {Object} target
 * @param {Array<{id: string, rule: Object}>} criteria
 * @param {number[]} weights  one weight per criterion, same order as `criteria`
 */
export function scoreLocationsWithWeights(locations, target, criteria, weights) {
  const S = locations.map((loc) => criteria.map((c) => criterionSimilarity(c, loc.values, target)));
  return buildScored(locations, S, criteria, weights);
}

function buildScored(locations, S, criteria, weights) {
  return locations.map((loc, i) => {
    const scores = Object.fromEntries(criteria.map((c, j) => [c.id, S[i][j]]));
    let num = 0, den = 0;
    S[i].forEach((s, j) => { if (s != null) { num += weights[j] * s; den += weights[j]; } });
    return { ...loc, scores, total: den ? num / den : 0 };
  });
}

export function topN(scored, n = 5) {
  return [...scored].sort((a, b) => b.total - a.total).slice(0, n);
}
