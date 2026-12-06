import { CRITERIA, CATEGORIES, CRITERIA_IDS, VALUE_KEYS, PRESETS, RULES, categoryOf, inCoverage } from "./criteria.js";
import { loadData } from "./data.js";
import { marsProfileAt, marsGridProfileAt, scoreLocationsWithWeights, topN, angularDistance } from "./scoring.js";
import { frozenWeights, buildPyramid, search as prunedSearch } from "./analog-search.js";
import { startStarfield } from "./background.js";
import { cesiumAvailable, initIon, createMarsViewer, createEarthViewer } from "./globes.js";
import { photosAvailable, imagesFor, mountStreetView, onGoogleDenied } from "./photos.js";
import { rampColor } from "./score-field.js";
import {
  setupChartDefaults, drawGrouped, drawMetric, drawWeights, drawScatter, drawProfile, drawRanking, metricLabel, TOP_COLORS,
} from "./charts.js";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const state = {
  data: null,
  importance: [...PRESETS.Balanced],
  target: null,        // { lat, lon, profile, neighbors }
  result: null,        // { scored, means, spread, weights, top, sites, search }
  selectedId: null,
  pyramid: null,       // cached zoom pyramid over the grid (built once per dataset)
  layer: "total",
  mode: "bars",        // Earth map style: "bars", "color" or "chart"
  rank: { show: "all", sort: "desc", page: 0 },   // Chart view controls
  mars: null,
  earth: null,
  earthPromise: null,
};

// ------------------------------------------------------------------ helpers
function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
const fmtLat = (lat) => `${Math.abs(lat).toFixed(2)}° ${lat >= 0 ? "N" : "S"}`;
const fmtLon = (lon) => `${Math.abs(lon).toFixed(2)}° ${lon >= 0 ? "E" : "W"}`;
const fmt = (x, d = 2) => (x == null || Number.isNaN(x) ? "–" : Number(x).toFixed(d));
const normLon = (lon) => ((((lon + 180) % 360) + 360) % 360) - 180;

// Mars profile values are raw measurements in each criterion's own unit (mineral
// abundance, metres, kelvin...), not 0-1 scores, so a bar's length is the value's
// position within that criterion's range across all Mars regions (anchored at 0).
const marsRanges = new WeakMap();
// Values of one criterion across the dense Mars grid when loaded, else across the named regions.
function marsValues(data, id) {
  const g = data.marsGrid;
  if (g) {
    const i = g.col[id];
    return i == null ? [] : g.points.map((p) => p[i]);
  }
  return data.marsRegions.map((r) => r.values[id]);
}
function marsRange(data, id) {
  let cache = marsRanges.get(data);
  if (!cache) marsRanges.set(data, (cache = {}));
  if (!cache[id]) {
    const vs = marsValues(data, id).filter((v) => v != null && !Number.isNaN(v));
    cache[id] = vs.length ? { lo: Math.min(0, ...vs), hi: Math.max(...vs) } : { lo: 0, hi: 0 };
  }
  return cache[id];
}
function barPercent(v, data, id) {
  if (v == null || Number.isNaN(v)) return 0;
  const { lo, hi } = marsRange(data, id);
  if (hi <= lo) return 0;
  return Math.min(100, Math.max(0, ((v - lo) / (hi - lo)) * 100));
}
// Readable for any magnitude: 250, 6.69, 0.0198, 1.7e-4.
function fmtValue(v) {
  if (v == null || Number.isNaN(v)) return "–";
  const a = Math.abs(v);
  if (a === 0) return "0";
  if (a >= 100) return v.toFixed(0);
  if (a >= 10) return v.toFixed(1);
  if (a >= 0.01) return v.toFixed(2);
  return v.toExponential(1);
}

let toastTimer;
function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
}

// ------------------------------------------------------------- page effects
/** Hide every logo slot if the logo image is missing, instead of showing broken images. */
function setupLogo() {
  const img = $(".brand-logo");
  if (!img) return;
  const missing = () => document.documentElement.classList.add("no-logo");
  if (img.complete && img.naturalWidth === 0) missing();
  else img.addEventListener("error", missing, { once: true });
}

/**
 * Scroll-linked fade: each .reveal block gets --reveal from 0 to 1 as it moves
 * up the viewport. The CSS mask uses it so a block's top appears before its
 * bottom. On load, blocks already on screen fade in over time, top to bottom.
 * Once fully shown a block stays shown.
 */
const REVEAL_MS = 1400;
let revealT0 = 0, revealRaf = 0;
function updateReveals(now = performance.now()) {
  revealRaf = 0;
  const vh = window.innerHeight;
  let pending = false;
  $$(".reveal:not(.in)").forEach((el) => {
    const r = el.getBoundingClientRect();
    if (!r.height) return;   // hidden (e.g. results before the first run)
    // Fully shown once the block's top is about a third of the way up the screen,
    // however tall the block is.
    const byScroll = (vh - r.top) / Math.min(r.height + vh * 0.25, vh * 0.65);
    const byTime = (now - revealT0 - Math.max(0, r.top) * 0.6) / REVEAL_MS;
    const p = Math.max(0, Math.min(1, byScroll, byTime));
    if (p >= 1) { el.classList.add("in"); el.style.removeProperty("--reveal"); return; }
    el.style.setProperty("--reveal", p.toFixed(3));
    if (byTime < 1 && byScroll >= 1) pending = true;   // still animating on its own
  });
  if (pending) revealRaf = requestAnimationFrame(updateReveals);
}
function observeReveals() {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    $$(".reveal").forEach((el) => el.classList.add("in"));
    return;
  }
  if (!revealT0) {
    revealT0 = performance.now();
    window.addEventListener("scroll", () => { if (!revealRaf) revealRaf = requestAnimationFrame(updateReveals); }, { passive: true });
    window.addEventListener("resize", () => { if (!revealRaf) revealRaf = requestAnimationFrame(updateReveals); });
  }
  if (!revealRaf) revealRaf = requestAnimationFrame(updateReveals);
}

function setupNav() {
  const nav = $("#nav");
  const onScroll = () => nav.classList.toggle("scrolled", window.scrollY > 30);
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  const steps = $$(".step");
  if (!("IntersectionObserver" in window)) return;
  const obs = new IntersectionObserver((entries) => {
    entries.forEach((e) => {
      if (e.isIntersecting) steps.forEach((s) => s.classList.toggle("is-active", s.dataset.step === e.target.id));
    });
  }, { threshold: 0.3 });
  ["#priorities", "#target", "#results", "#how"].forEach((id) => obs.observe($(id)));
}

// --------------------------------------------------------------- priorities
function renderCriteria() {
  const grid = $("#criteriaGrid");
  grid.innerHTML = "";
  CATEGORIES.forEach((cat, i) => {
    const block = document.createElement("div");
    block.className = "category-block";
    block.id = `page-${cat.id}`;
    block.setAttribute("role", "group");
    block.setAttribute("aria-label", cat.name);
    block.style.setProperty("--cat", cat.color);
    block.innerHTML = `<h3 class="category-title">${i + 1}. ${esc(cat.name)}</h3><div class="category-cards"></div>`;
    const cards = $(".category-cards", block);
    CRITERIA.forEach((c, k) => {
      if (c.category !== cat.id) return;
      const card = document.createElement("article");
      card.className = "crit-card";
      card.innerHTML = `
        <div class="crit-text">
          <label for="sl-${c.id}">${esc(c.name)}</label>
          <p class="crit-measures">${esc(c.measures.join(", "))}</p>
        </div>
        <input class="slider" id="sl-${c.id}" type="range" min="0" max="1" step="0.05" data-k="${k}" />
        <output class="crit-value" id="val-${c.id}" for="sl-${c.id}"></output>
        <button type="button" class="info-btn" aria-expanded="false" aria-controls="info-${c.id}" aria-label="About ${esc(c.name)}">i</button>
        <div class="crit-info" id="info-${c.id}" role="region" aria-label="${esc(c.name)} details">
          <p>${esc(c.rationale)}</p>
          <dl>
            <dt>Earth</dt><dd>${c.earth.map(esc).join("<br>")}</dd>
            <dt>Mars</dt><dd>${c.mars.map(esc).join("<br>")}</dd>
            <dt>Rule</dt><dd>${(c.parts || [{ name: c.name, rule: c.rule }]).map((p) => `${esc(p.name)}: ${p.scored === false ? "not covered" : esc(RULES[p.rule.type].label)}`).join("<br>")}</dd>
          </dl>
          ${c.note ? `<p class="crit-note">${esc(c.note)}</p>` : ""}
        </div>`;
      cards.appendChild(card);
    });
    grid.appendChild(block);
  });
  // Pad shorter pages with empty rows so every page's lines sit in the same place.
  const rows = Math.max(...$$(".category-cards", grid).map((c) => c.children.length));
  $$(".category-cards", grid).forEach((c) => {
    while (c.children.length < rows) c.insertAdjacentHTML("beforeend", '<div class="crit-card is-spacer" aria-hidden="true"></div>');
  });

  // Info opens as a dropdown over the cards below (no layout change); one open at a time.
  const closeInfo = (except) => $$(".crit-card.is-open", grid).forEach((card) => {
    if (card === except) return;
    card.classList.remove("is-open");
    $(".info-btn", card).setAttribute("aria-expanded", "false");
  });
  $$(".info-btn", grid).forEach((btn) => btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const card = btn.closest(".crit-card");
    closeInfo(card);
    const open = card.classList.toggle("is-open");
    btn.setAttribute("aria-expanded", String(open));
    // A fading block is masked, and the mask would clip the dropdown: show it fully.
    if (open) { const r = card.closest(".reveal:not(.in)"); if (r) { r.classList.add("in"); r.style.removeProperty("--reveal"); } }
  }));
  document.addEventListener("click", (e) => { if (!e.target.closest(".crit-info")) closeInfo(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeInfo(); });
  $$(".slider", grid).forEach((sl) => {
    sl.addEventListener("input", () => { state.importance[+sl.dataset.k] = +sl.value; syncSliders(); });
    sl.addEventListener("change", () => { if (state.result) runAnalysis({ quiet: true }); });
  });

  const presets = $("#presets");
  Object.keys(PRESETS).forEach((name) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = name;
    b.addEventListener("click", () => {
      state.importance = [...PRESETS[name]];
      syncSliders();
      if (state.result) runAnalysis({ quiet: true });
    });
    presets.appendChild(b);
  });
  setupPages();
  syncSliders();
}

/**
 * Priorities as a paged form: one category per page, a step bar to go back to
 * any page already visited, and Back/Next. Next on the last page moves on to
 * the Mars target.
 */
function setupPages() {
  const steps = $("#formSteps"), blocks = $$(".category-block");
  const prev = $("#pagePrev"), next = $("#pageNext");
  let page = 0, furthest = 0;
  steps.innerHTML = CATEGORIES.map((cat, i) =>
    `<li><button type="button" data-page="${i}" aria-controls="page-${cat.id}">${i + 1}<span>. ${esc(cat.name)}</span></button></li>`).join("");
  const stepBtns = $$("button", steps);

  // Pages share one layout, so changing page never scrolls: only the text changes.
  const show = (i) => {
    page = i;
    furthest = Math.max(furthest, i);
    blocks.forEach((b, k) => {
      b.classList.toggle("is-current", k === i);
      b.inert = k !== i;
    });
    stepBtns.forEach((b, k) => {
      if (k === i) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
      b.classList.toggle("is-done", k < furthest && k !== i);
      b.disabled = k > furthest;
    });
    prev.disabled = i === 0;
    const last = i === blocks.length - 1;
    next.textContent = last ? "Mars target" : "Next";
    $("#pageCount").textContent = `${i + 1} of ${blocks.length}`;
  };
  stepBtns.forEach((b) => b.addEventListener("click", () => show(+b.dataset.page)));
  prev.addEventListener("click", () => show(Math.max(0, page - 1)));
  next.addEventListener("click", () => {
    if (page < blocks.length - 1) show(page + 1);
    else $("#target").scrollIntoView({ behavior: "smooth", block: "start" });
  });
  show(0);
}

function syncSliders() {
  CRITERIA.forEach((c, k) => {
    const v = state.importance[k];
    const sl = $(`#sl-${c.id}`);
    sl.value = v;
    sl.style.setProperty("--pct", `${v * 100}%`);
    sl.style.setProperty("--thumb", `rgb(${rampColor(v).map((x) => x | 0).join(",")})`);
    sl.closest(".crit-card").classList.toggle("is-off", v === 0);
    $(`#val-${c.id}`).textContent = fmt(v);
  });
  $$("#presets button").forEach((b) => {
    const p = PRESETS[b.textContent];
    b.classList.toggle("is-active", p.every((v, k) => Math.abs(v - state.importance[k]) < 1e-9));
  });
  updateRunButton();
}

function updateRunButton() {
  const allZero = state.importance.every((v) => v === 0);
  $("#runBtn").disabled = !state.target || allZero;
}

// -------------------------------------------------------------- mars target
function renderQuickPicks() {
  const wrap = $("#quickPicks");
  const picks = ["Jezero Crater", "Gale Crater", "Arsia Mons", "Phoenix landing site", "Hellas Planitia", "Meridiani Planum", "Mawrth Vallis", "Arcadia Planitia"];
  picks.forEach((name) => {
    const r = state.data.marsRegions.find((x) => x.name === name);
    if (!r) return;
    const b = document.createElement("button");
    b.type = "button";
    b.className = "chip";
    b.textContent = name;
    b.addEventListener("click", () => setTarget(r.lat, r.lon, { fly: true }));
    wrap.appendChild(b);
  });
}

function setTarget(lat, lon, { fly = false } = {}) {
  lon = normLon(lon);
  // Named regions only label the spot; with a dense grid the values are the grid
  // cell's own (null stays null), otherwise they are blended from the nearest regions.
  const { values: blended, neighbors } = marsProfileAt(lat, lon, state.data.marsRegions, VALUE_KEYS);
  const values = marsGridProfileAt(state.data.marsGrid, lat, lon, VALUE_KEYS) ?? blended;
  // Invalidate any criterion whose Mars source doesn't cover (lat, lon). Nulls are
  // then dropped from similarity, mean, spread, weight and total in scoring.js.
  const profile = { ...values };
  for (const c of CRITERIA) {
    if (!inCoverage(c, "mars", lat, lon)) for (const p of c.scoring) profile[p.key] = profile[c.id] = null;
  }
  state.target = { lat, lon, profile, neighbors };
  $("#latInput").value = lat.toFixed(2);
  $("#lonInput").value = lon.toFixed(2);
  $("#coordError").textContent = "";
  state.mars?.setTarget(lat, lon, fly);
  $$("#quickPicks .chip").forEach((c) => {
    const r = state.data.marsRegions.find((x) => x.name === c.textContent);
    c.classList.toggle("is-active", Boolean(r) && Math.abs(r.lat - lat) < 1e-6 && Math.abs(r.lon - lon) < 1e-6);
  });

  const readout = $("#targetReadout");
  readout.hidden = false;
  readout.innerHTML = `
    <div class="coord-big">${fmtLat(lat)}, ${fmtLon(lon)}</div>
    <p class="near">${esc(neighbors[0].r.name)}</p>
    <div class="profile-list">
      ${CRITERIA.map((c) => {
        const v = profile[c.id];
        const na = v == null;
        return `
        <div class="profile-row${na ? " is-na" : ""}" style="--cat:${categoryOf(c).color}">
          <span>${esc(c.short)}</span><span class="bar"><i data-w="${barPercent(v, state.data, c.id)}"></i></span><span class="v">${fmtValue(v)}</span>
        </div>`;
      }).join("")}
    </div>`;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    $$(".profile-row i", readout).forEach((i) => { i.style.width = `${i.dataset.w}%`; });
  }));
  updateRunButton();
  // Results follow the target immediately; the button only jumps to them.
  if (!state.importance.every((v) => v === 0)) runAnalysis({ quiet: Boolean(state.result) });
}

function setupCoordForm() {
  // Plain button + Enter key instead of a form element: sandboxed embeds block form submission.
  const submit = () => {
    const lat = parseFloat($("#latInput").value);
    const lon = parseFloat($("#lonInput").value);
    const err = $("#coordError");
    if (!Number.isFinite(lat) || lat < -90 || lat > 90) { err.textContent = "Latitude: −90 to 90"; return; }
    if (!Number.isFinite(lon) || lon < -180 || lon > 180) { err.textContent = "Longitude: −180 to 180"; return; }
    setTarget(lat, lon, { fly: true });
  };
  $("#coordSetBtn").addEventListener("click", submit);
  ["#latInput", "#lonInput"].forEach((id) => $(id).addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); submit(); }
  }));
}

function initMarsWhenNear() {
  const shell = $("#marsViewer");
  const loading = $("#marsLoading");
  const cursor = $("#marsCursor");
  if (!cesiumAvailable()) {
    loading.classList.add("error");
    loading.innerHTML = "<p>3D globe unavailable</p>";
    return;
  }
  let started = false;
  const start = async () => {
    if (started) return;
    started = true;
    try {
      state.mars = await createMarsViewer(shell, {
        regions: state.data.marsRegions,
        onPick: (lat, lon) => setTarget(lat, lon, { fly: false }),
        onStatus: (src) => { $("#marsSource").textContent = src; },
        // Live coordinates under the cursor.
        onHover: (ll, pos) => {
          if (!ll) { cursor.hidden = true; return; }
          cursor.textContent = `${fmtLat(ll.lat)}  ${fmtLon(ll.lon)}`;
          cursor.style.left = `${pos.x}px`;
          cursor.style.top = `${pos.y}px`;
          cursor.hidden = false;
        },
      });
      if (state.target) state.mars.setTarget(state.target.lat, state.target.lon, false);
      loading.classList.add("done");
    } catch (err) {
      console.error(err);
      loading.classList.add("error");
      loading.innerHTML = `<p>Mars globe failed: ${esc(err.message || err)}</p>`;
    }
  };
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { io.disconnect(); start(); } }, { rootMargin: "800px 0px" });
    io.observe(shell);
  } else start();
}

// ---------------------------------------------------------------- analysis
function runAnalysis({ quiet = false } = {}) {
  if (!state.target) return;
  if (state.importance.every((v) => v === 0)) return;
  const { sites, grid } = state.data;
  // analog-search methodology: freeze weights from a sample of the grid (the
  // large, representative population), then score every location — sites and
  // every grid cell — with the same weights. This matches analog_search.py
  // and decouples the ranking from the specific set of candidates.
  const target = state.target.profile;
  // With no Earth grid (none is built yet) the weights are frozen from the named sites instead.
  const fw = frozenWeights(grid.length ? grid : sites, target, state.importance, CRITERIA);
  // Candidates are the Earth grid cells (any land latitude/longitude). Only when no grid has been
  // built are the named sites ranked instead.
  const scored = scoreLocationsWithWeights(grid.length ? grid : sites, target, CRITERIA, fw.weights);
  const scoredSites = scored;
  // Pruned branch-and-bound search over the grid confirms the top grid analog
  // and reports how much work it saved; cheap on this dataset but the
  // diagnostic is useful and the code path is the same one documented in
  // analog_search.py.
  let searchRes = { stats: null };
  if (grid.length) {
    if (!state.pyramid) state.pyramid = buildPyramid(grid, state.data.gridStep ?? 2.5, CRITERIA);
    searchRes = prunedSearch(grid, state.pyramid, target, fw.weights, CRITERIA, { topK: 5 });
  }
  const top = topN(scoredSites, 5);
  // The pruned search is exact, so it must agree with scoring every cell; flag it if it ever does not.
  if (searchRes.top && searchRes.top.some((r, i) => grid[r.index].id !== top[i]?.id && Math.abs(r.total - top[i]?.total) > 1e-9)) {
    console.warn("Pruned search and full scoring disagree on the top 5", searchRes.top.map((r) => grid[r.index].id), top.map((t) => t.id));
  }
  state.result = {
    scored, means: fw.means, spread: fw.spread, weights: fw.weights,
    sites: scoredSites, top, search: searchRes.stats,
  };
  if (!state.selectedId || !scoredSites.some((s) => s.id === state.selectedId) || !quiet) state.selectedId = top[0].id;

  const section = $("#results");
  const firstTime = section.classList.contains("is-hidden");
  section.classList.remove("is-hidden");
  $('.step[data-step="results"]').classList.remove("is-locked");
  // Newly shown results fade in as they scroll into view.
  observeReveals();

  renderTopCards();
  renderDetail();
  renderCharts();
  if (state.mode === "chart") applyLayer();   // the Chart view does not wait for the globe
  ensureEarth().then((earth) => {
    if (!earth) return;
    earth.setTopMarkers(top);
    applyLayer();
    if (firstTime || !quiet) earth.flyTo(top[0].lat, top[0].lon);
  });
}

/** The named site closest to a grid cell, if one lies within `maxKm`: {site, km}. */
function nearestSite(loc, maxKm = 500) {
  let best = null;
  for (const s of state.data.sites) {
    const km = angularDistance(loc.lat, loc.lon, s.lat, s.lon) * 6371;
    if (km <= maxKm && (!best || km < best.km)) best = { site: s, km };
  }
  return best;
}

/** Title for a location: a named site's name, or the coordinates of a grid cell. */
function placeName(loc) {
  return loc.kind === "site" ? loc.name.split(",")[0] : `${fmtLat(loc.lat)}, ${fmtLon(loc.lon)}`;
}

/** Secondary line: a site's country, or the nearest named site to a grid cell. */
function placeNote(loc) {
  if (loc.kind === "site") return loc.country || "";
  const n = nearestSite(loc);
  return n ? `Near ${n.site.name.split(",")[0]} (${Math.round(n.km)} km)` : "Earth grid cell";
}

function renderTopCards() {
  const wrap = $("#topCards");
  wrap.innerHTML = state.result.top.map((s, i) => `
    <button type="button" class="panel top-card" data-id="${esc(s.id)}">
      ${photosAvailable() ? `<div class="card-photo" data-lat="${s.lat}" data-lon="${s.lon}"><div class="view-img"><img alt="" /></div></div>` : ""}
      <div class="top-head"><span class="rank">${i + 1}</span><strong class="top-score">${fmt(s.total, 3)}</strong></div>
      <div class="score-bar"><i data-w="${s.total * 100}"></i></div>
      <h4>${esc(placeName(s))}</h4>
      <p class="where">${esc(placeNote(s))}</p>
      <div class="mini-bars" aria-hidden="true">
        ${CRITERIA.map((c) => `<i style="--cat:${categoryOf(c).color}" data-h="${(s.scores[c.id] ?? 0) * 100}" title="${esc(c.short)}: ${fmt(s.scores[c.id])}"></i>`).join("")}
      </div>
    </button>`).join("");
  requestAnimationFrame(() => requestAnimationFrame(() => {
    $$(".score-bar i", wrap).forEach((b) => { b.style.width = `${b.dataset.w}%`; });
    $$(".mini-bars i", wrap).forEach((b) => { b.style.height = `${b.dataset.h}%`; });
  }));
  $$(".top-card", wrap).forEach((card) => {
    card.addEventListener("click", () => selectLocation(card.dataset.id, { fly: true }));
  });
  // Each card shows a ground-level image when one exists near its coordinates, else the satellite view.
  $$(".card-photo", wrap).forEach((slot) => {
    const lat = +slot.dataset.lat, lon = +slot.dataset.lon;
    showImage(slot, () => imagesFor(lat, lon).then((r) => (r ? [r.ground, r.satellite] : [])), { interactive: false });
  });
  highlightSelected();
}

/**
 * Show the first candidate image that loads in `slot` (an element holding a
 * .view-img with an <img>); remove the slot when none do. Cards show Street
 * View as a Static image; the interactive detail view shows the live
 * panorama. If Google rejects the key after a panorama has been drawn, the
 * panorama is removed and the slot is filled again from the remaining sources.
 */
async function showImage(slot, getCandidates, { interactive = false } = {}) {
  const box = $(".view-img", slot), img = $("img", box);
  const loadImg = (src) => new Promise((resolve) => {
    img.onload = () => resolve(true);
    img.onerror = () => resolve(false);
    img.src = src;
  });
  const candidates = await getCandidates();
  for (const im of candidates.filter(Boolean)) {
    if (!slot.isConnected) return;
    let ok = false;
    if (im.kind === "streetview" && interactive) {
      // The detail panel's live panorama (the page only ever has one).
      img.removeAttribute("src");
      const pano = document.createElement("div");
      pano.className = "pano";
      box.appendChild(pano);
      ok = await mountStreetView(pano, im);
      if (!ok) { pano.remove(); continue; }
      onGoogleDenied(() => {
        pano.remove();
        slot.classList.remove("is-loaded");
        if (slot.isConnected) showImage(slot, getCandidates, { interactive });
      });
    } else {
      // Cards use the Street View Static image only; if it fails, the next source.
      ok = await loadImg(im.src);
    }
    if (ok && slot.isConnected) { slot.classList.add("is-loaded"); return; }
  }
  if (slot.isConnected) slot.remove();
}

function highlightSelected() {
  $$(".top-card").forEach((c) => c.classList.toggle("is-selected", c.dataset.id === state.selectedId));
}

function findLocation(id) {
  return state.result.scored.find((l) => l.id === id);
}

function selectLocation(id, { fly = false } = {}) {
  const loc = findLocation(id);
  if (!loc) return;
  state.selectedId = id;
  highlightSelected();
  renderDetail();
  drawMetric(state.result.sites, $("#metricSelect").value, state.selectedId);
  renderRanking();
  if (fly) state.earth?.flyTo(loc.lat, loc.lon);
}

function renderDetail() {
  const loc = findLocation(state.selectedId);
  const panel = $("#detailPanel");
  if (!loc) { panel.innerHTML = ""; return; }
  const title = placeName(loc);
  panel.innerHTML = `
    <h3 class="detail-title">${esc(title)}</h3>
    <p class="where">${esc(placeNote(loc))}</p>
    <div class="detail-total"><strong>${fmt(loc.total, 3)}</strong></div>
    ${photosAvailable() ? `<div class="detail-views">
      <div class="view" data-kind="ground"><div class="view-img"><img alt="Ground-level view near ${esc(title)}" /></div></div>
      <div class="view" data-kind="satellite"><div class="view-img"><img alt="Satellite view of ${esc(title)}" /></div></div>
    </div>` : ""}
    <div class="chart-box"><canvas id="profileChart" aria-label="Similarity per criterion compared with the mean of the sampled Earth cells" role="img"></canvas></div>
    <div class="table-wrap"><table class="score-table">
      <thead><tr><th>Criterion</th><th>Score</th><th>Weight</th></tr></thead>
      <tbody>
      ${CRITERIA.map((c, k) => `<tr style="--cat:${categoryOf(c).color}"><td><span class="dot"></span>${esc(c.short)}</td><td>${fmt(loc.scores[c.id], 3)}</td><td>${fmt(state.result.weights[k], 3)}</td></tr>`).join("")}
      </tbody>
    </table></div>`;
  drawProfile(loc, state.result.means);
  if (photosAvailable()) renderDetailViews(loc);
}

function renderDetailViews(loc) {
  const views = $(".detail-views");
  const images = () => imagesFor(loc.lat, loc.lon);
  showImage($('.view[data-kind="ground"]', views), () => images().then((r) => [r?.ground]), { interactive: true });
  showImage($('.view[data-kind="satellite"]', views), () => images().then((r) => [r?.satellite]));
}

function renderCharts() {
  const { top, sites, scored, weights } = state.result;
  drawGrouped(top);
  drawMetric(sites, $("#metricSelect").value, state.selectedId);
  drawWeights(weights);
  drawScatter(scored, top, $("#scatterX").value, $("#scatterY").value);
}

function setupChartControls() {
  const options = [["total", "Total score"], ...CRITERIA.map((c) => [c.id, c.name])];
  const fill = (sel, value) => {
    sel.innerHTML = options.map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join("");
    sel.value = value;
  };
  fill($("#metricSelect"), "total");
  fill($("#scatterX"), "chemistry");
  fill($("#scatterY"), "total");
  $("#metricSelect").addEventListener("change", () => state.result && drawMetric(state.result.sites, $("#metricSelect").value, state.selectedId));
  ["#scatterX", "#scatterY"].forEach((id) => $(id).addEventListener("change", () => {
    if (state.result) drawScatter(state.result.scored, state.result.top, $("#scatterX").value, $("#scatterY").value);
  }));
}

/** Method section: scoring rule per criterion. */
function renderRules() {
  // Formal layout: numbered criterion spans its component rows; columns are Component | Rule | Formula.
  const rule = (ru) => {
    const r = RULES[ru.type];
    const extra = ru.type === "gap" ? `, scale ${ru.scale}${ru.unit ? ` ${ru.unit}` : ""}` : "";
    return `<td class="rules-rule">${esc(r.label)}</td><td class="rules-formula">${esc(r.formula)}${esc(extra)}</td>`;
  };
  const rows = CRITERIA.map((c, i) => {
    const parts = c.parts || [{ name: c.name, rule: c.rule }];
    return parts.map((p, j) => {
      const head = j === 0
        ? `<th scope="rowgroup" rowspan="${parts.length}" class="rules-crit"><span class="rules-no">${i + 1}</span>${esc(c.name)}</th>`
        : "";
      const body = p.scored === false
        ? `<td class="rules-rule rules-na" colspan="2">Not covered</td>`
        : rule(p.rule);
      return `<tr class="${j === 0 ? "rules-first" : ""}">${head}<td class="rules-part">${esc(p.name)}</td>${body}</tr>`;
    }).join("");
  }).join("");
  $("#rulesTable").innerHTML = `
    <caption>Table 1. Similarity rule applied to each component of each criterion (Δ = Earth value − Mars value).</caption>
    <thead><tr><th scope="col">Criterion</th><th scope="col">Component</th><th scope="col">Rule</th><th scope="col">Similarity s<sub>ik</sub></th></tr></thead>
    <tbody>${rows}</tbody>`;
}

// ------------------------------------------------------------------ earth
function setupLayerPicker() {
  const wrap = $("#layerPicker");
  const layers = [["total", "Total"], ...CRITERIA.map((c) => [c.id, c.short])];
  wrap.innerHTML = layers.map(([id, label]) => `<button type="button" class="chip${id === state.layer ? " is-active" : ""}" data-layer="${id}">${esc(label)}</button>`).join("");
  $$(".chip", wrap).forEach((b) => b.addEventListener("click", () => {
    state.layer = b.dataset.layer;
    $$(".chip", wrap).forEach((x) => x.classList.toggle("is-active", x === b));
    $("#metricSelect").value = state.layer;
    if (state.result) drawMetric(state.result.sites, state.layer, state.selectedId);
    applyLayer();
  }));
  $$("#viewToggle button").forEach((b) => b.addEventListener("click", () => {
    state.mode = b.dataset.mode;
    $$("#viewToggle button").forEach((x) => x.classList.toggle("is-active", x === b));
    applyLayer();
  }));
  setupRankView();
  // The Chart view starts below the layer bar, which wraps to more rows on narrow screens.
  const shell = $(".earth-shell");
  const sync = () => shell.style.setProperty("--layers-h", `${wrap.offsetHeight}px`);
  if ("ResizeObserver" in window) new ResizeObserver(sync).observe(wrap);
  sync();
}

const PAGE = 20;
function setupRankView() {
  const group = (id, key) => $$(`#${id} button`).forEach((b) => b.addEventListener("click", () => {
    state.rank[key] = b.dataset[key];
    state.rank.page = 0;
    $$(`#${id} button`).forEach((x) => x.classList.toggle("is-active", x === b));
    renderRanking();
  }));
  group("rankShow", "show");
  group("rankSort", "sort");
  $("#rankPrev").addEventListener("click", () => { state.rank.page--; renderRanking(); });
  $("#rankNext").addEventListener("click", () => { state.rank.page++; renderRanking(); });
}

/** Chart view: the current layer's scores for every location, ranked, one page at a time. */
function renderRanking() {
  if (state.mode !== "chart" || !state.result) return;
  const metric = state.layer;
  const valueOf = (l) => (metric === "total" ? l.total : l.scores[metric]);
  const all = state.result.scored.filter((l) => valueOf(l) != null).sort((a, b) => valueOf(b) - valueOf(a));
  const vals = all.map(valueOf), min = vals[vals.length - 1], max = vals[0], span = max - min || 1;
  const rankOf = new Map(all.map((l, i) => [l.id, i + 1]));
  let list = state.rank.show === "all" ? all : all.filter((l) => l.kind === state.rank.show);
  if (state.rank.sort === "asc") list = [...list].reverse();
  const pages = Math.max(1, Math.ceil(list.length / PAGE));
  state.rank.page = Math.max(0, Math.min(pages - 1, state.rank.page));
  const start = state.rank.page * PAGE, page = list.slice(start, start + PAGE);
  const coords = (l) => `${fmtLat(l.lat)}, ${fmtLon(l.lon)}`;
  const rows = page.map((l) => {
    const name = l.kind === "site" ? l.name.split(",")[0] : coords(l);
    return { loc: l, value: valueOf(l), t: (valueOf(l) - min) / span, rank: rankOf.get(l.id), name, coords: coords(l), label: `${rankOf.get(l.id)}  ${name}` };
  });
  $("#rankRange").textContent = list.length ? `${start + 1}–${start + page.length} of ${list.length.toLocaleString("en-US")}` : "None";
  $("#rankPrev").disabled = state.rank.page === 0;
  $("#rankNext").disabled = state.rank.page >= pages - 1;
  drawRanking(rows, {
    metric, total: all.length, topIds: new Set(state.result.top.map((t) => t.id)), selectedId: state.selectedId,
    onPick: (loc) => selectLocation(loc.id),
  });
}

/** Score range of the current layer over every location (for the legend in any view). */
function layerRange(valueOf) {
  let min = Infinity, max = -Infinity;
  for (const l of state.result.scored) { const v = valueOf(l); if (v == null) continue; if (v < min) min = v; if (v > max) max = v; }
  return { min, max };
}

function applyLayer() {
  if (!state.result) return;
  const metric = state.layer;
  const valueOf = (l) => (metric === "total" ? l.total : l.scores[metric]);
  const chart = state.mode === "chart";
  $(".earth-shell").classList.toggle("is-chart", chart);
  $("#rankView").hidden = !chart;
  if (chart) renderRanking();
  else if (state.earth) {
    state.earth.setMode(state.mode);
    state.earth.setBars(state.result.scored, valueOf);
  }
  if (!chart && !state.earth) return;
  const { min, max } = layerRange(valueOf);
  const noData = !Number.isFinite(min);   // no location has a score on this layer
  $("#legend").innerHTML = `
    <h5>${esc(metricLabel(metric))}</h5>
    <div class="ramp"></div>
    <div class="ticks">${noData
      ? "<span>No Earth data for this criterion</span>"
      : `<span>${fmt(min)}</span><span>${fmt((min + max) / 2)}</span><span>${fmt(max)}</span>`}</div>`;
}

function ensureEarth() {
  if (state.earthPromise) return state.earthPromise;
  const loading = $("#earthLoading");
  if (!cesiumAvailable()) {
    loading.classList.add("error");
    loading.innerHTML = "<p>3D globe unavailable</p>";
    state.earthPromise = Promise.resolve(null);
    return state.earthPromise;
  }
  const tooltip = $("#earthTooltip");
  state.earthPromise = createEarthViewer($("#earthViewer"), {
    coastlines: state.data.coastlines,
    gridStep: state.data.gridStep ?? undefined,
    onHover: (loc, pos) => {
      if (!loc) { tooltip.hidden = true; return; }
      const v = state.layer === "total" ? loc.total : loc.scores[state.layer];
      const name = loc.kind === "site" ? loc.name.split(",")[0] : `${fmtLat(loc.lat)}, ${fmtLon(loc.lon)}`;
      tooltip.innerHTML = `<b>${esc(name)}</b><span>${esc(metricLabel(state.layer))}</span><strong>${fmt(v, 3)}</strong>`;
      tooltip.style.left = `${pos.x}px`;
      tooltip.style.top = `${pos.y}px`;
      tooltip.hidden = false;
    },
    onPick: (loc) => { if (loc?.id) selectLocation(loc.id); },
  }).then((earth) => {
    state.earth = earth;
    loading.classList.add("done");
    // Cesium's data credits, which are hidden on the globe itself.
    if (earth.viewer?.creditDisplay?.showLightbox) {
      const link = $("#dataAttribution");
      link.hidden = false;
      link.addEventListener("click", () => {
        const credits = state.earth?.viewer?.creditDisplay;
        if (!credits?.showLightbox) { link.hidden = true; return; }   // switched to the offline globe
        $(".earth-shell").scrollIntoView({ behavior: "smooth", block: "center" });
        credits.showLightbox();
      });
    }
    return earth;
  }).catch((err) => {
    console.error(err);
    loading.classList.add("error");
    loading.innerHTML = `<p>Earth globe failed: ${esc(err.message || err)}</p>`;
    return null;
  });
  return state.earthPromise;
}

/** Criteria with no value on any candidate Earth location have no effect on the ranking: say so. */
function markCriteriaWithoutEarthData() {
  const candidates = state.data.grid.length ? state.data.grid : state.data.sites;
  CRITERIA.forEach((c) => {
    if (candidates.some((l) => c.scoring.some((p) => l.values[p.key] != null))) return;
    const card = $(`#sl-${c.id}`)?.closest(".crit-card");
    if (!card) return;
    card.classList.add("no-earth-data");
    const measures = $(".crit-measures", card);
    // if (measures) measures.insertAdjacentHTML("afterend", '<p class="crit-measures crit-nodata">No Earth data loaded: this slider has no effect on the ranking.</p>');
  });
}

// ------------------------------------------------------------------- boot
async function boot() {
  startStarfield($("#starfield"));
  setupLogo();
  observeReveals();
  setupNav();
  initIon();
  setupChartDefaults();
  setupChartControls();
  setupLayerPicker();
  setupCoordForm();
  renderRules();
  $("#runBtn").addEventListener("click", () => $("#results").scrollIntoView({ behavior: "smooth", block: "start" }));

  try {
    state.data = await loadData();
  } catch (err) {
    console.error(err);
    toast("Could not load the analog dataset.");
    return;
  }
  $("#statCriteria").textContent = CRITERIA.length;
  $("#statSites").textContent = state.data.sites.length;
  // With a grid the named sites only label nearby grid cells; they are not ranked.
  if (state.data.grid.length) $('#rankShow button[data-show="site"]')?.remove();
  $("#statGrid").textContent = state.data.grid.length ? state.data.grid.length.toLocaleString("en-US") : "none";
  $("#statStep").textContent = state.data.gridStep ? `${state.data.gridStep}° × ${state.data.gridStep}°` : "n/a";
  $("#statRegions").textContent = state.data.marsRegions.length;

  renderCriteria();
  markCriteriaWithoutEarthData();
  renderQuickPicks();
  observeReveals();
  initMarsWhenNear();
}

boot();

// Exposed for debugging in the browser console.
window.__analog = { state, TOP_COLORS, angularDistance };
