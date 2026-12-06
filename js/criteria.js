// Criteria for similarities (CfS). Order here is the canonical order used by
// the data files, the scoring engine, sliders and charts.
//
// Each criterion carries the scoring rule from the project's Criteria settings
// (see js/scoring.js for the formulas) and the Earth / Mars datasets that
// measure it.
//
// `parts` lists the similarity criteria grouped under each one, with the same
// rules as analog_scoring.py / chemical_composition.py (shown in the Method
// table). `rule` is the one rule the site applies to its single value per criterion.

export const CATEGORIES = [
  { id: "rocks",   name: "Rocks and minerals",    color: "#4a8fe7" },
  { id: "terrain", name: "Landforms and terrain", color: "#9db8db" },
  { id: "climate", name: "Climate and radiation", color: "#2f5fa8" },
  { id: "water",   name: "Water, ice and salts",  color: "#d6dde8" },
];

// Scoring rules (labels shown in the method table).
export const RULES = {
  basic:           { label: "Basic",             formula: "smaller ÷ larger; if either is 0 (or negative): 1 ÷ (1 + |Δ|)" },
  basicLog:        { label: "Basic on logs",     formula: "Basic on log10(value + 1)" },
  gap:             { label: "Gap + scale",       formula: "1 ÷ (1 + |Δ| ÷ scale)" },
  fraction:        { label: "Fraction",          formula: "1 − |Δ|, never below 0" },
  match:           { label: "Match",             formula: "0.5 if same, 0 if not" },
  basicOrFraction: { label: "Basic or Fraction", formula: "Fraction if both are 0–1, otherwise Basic" },
};

export const CRITERIA = [
  {
    id: "rocks",
    name: "Rocks and minerals",
    short: "Rocks",
    category: "rocks",
    rule: { type: "basic" },
    parts: [
      { key: "rocks_basaltic", name: "Basaltic (olivine + pyroxenes + plagioclase)", rule: { type: "basic" } },
      { name: "Phyllosilicates / clay", rule: { type: "basic" }, scored: false },
      { key: "rocks_sulfate", name: "Sulfates", rule: { type: "basic" } },
      { key: "rocks_carbonate", name: "Carbonates", rule: { type: "basic" } },
      { key: "rocks_silica", name: "Silica / quartz", rule: { type: "basic" } },
    ],
    measures: ["Basaltic", "Phyllosilicates / clay", "Sulfates", "Carbonates", "Silica / quartz"],
    earth: ["ASTER-GED AG100 (not loaded yet)", "EMIT L2B V002 (not loaded yet)", "Landsat (not loaded yet)"],
    mars: ["TES mineral maps (ASU/JMARS, 8 px/°; 75°S–75°N)", "CRISM MTRDR (not loaded yet)", "OMEGA (not loaded yet)"],
    note: "Mars values are TES mineral abundances (surface fractions) averaged over each cell; the basaltic value is the sum of four minerals. Cells poleward of 75° or mostly without TES coverage have none, and a 0 means none detected, not confirmed absent (dusty areas such as Tharsis read 0). Clay has no TES map and is not scored. No Earth data is loaded yet, so this criterion is not included in the score for Earth. Carbonates occur in only a few Mars regions, mainly Nili Fossae.",
    rationale: "The chemical composition of minerals affects how instruments and drills behave and shapes the structure, materials and design of Mars equipment.",
  },
  {
    id: "chemistry",
    name: "Chemical composition",
    short: "Chemistry",
    category: "rocks",
    rule: { type: "basic" },
    parts: [
      { name: "Chemical composition: Cl, Fe, H₂O, K, Si, Th (Th in ppm)", rule: { type: "basic" } },
    ],
    measures: ["Cl, Fe, H₂O, K, Si, Th"],
    earth: ["GLiM lithology map (Hartmann & Moosdorf 2012)", "Class-average chemistry (Hartmann et al. 2012; Th by rock type from Van Schmus 1995)"],
    mars: ["Odyssey GRS"],
    note: "Both sides are the mean of the six elements (wt%, Th in ppm). Mars values are GRS measurements and a cell needs all six. Earth values are estimated from the dominant rock type of each cell, with Th assigned by rock type, so they are approximate; ice-covered cells have none.",
    rationale: "Surface chemistry sets the soil and dust a Mars crew would handle and the resources it could extract.",
  },
  {
    // Real data: topography value is elevation in meters (data/parsed/*.csv →
    // tools/csv_to_ui_json.mjs). Gap with a 1 km scale matches the
    // per-part rule and gives sensible scores across Earth/Mars elevations.
    id: "topography",
    name: "Topography",
    short: "Topography",
    category: "terrain",
    rule: { type: "gap", scale: 1000, unit: "m" },
    parts: [
      { name: "Local relief", rule: { type: "basic" }, scored: false },
      { name: "Roughness", rule: { type: "basic" }, scored: false },
      { name: "Elevation", rule: { type: "gap", scale: 1000, unit: "m" } },
      { name: "Slope", rule: { type: "basic" }, scored: false },
    ],
    measures: ["Local relief", "Roughness", "Elevation", "Slope"],
    earth: ["NASA POWER site elevation (cell centre)", "Copernicus DEM GLO-30 (not loaded yet)"],
    mars: ["MOLA MEGDR, 128 px/° (mean over the cell)"],
    note: "Only elevation is scored: Mars against the areoid, Earth against sea level. The Earth value is the elevation at the centre of each 2.5° cell, the Mars value the mean over the cell, so rugged Earth cells can differ. Relief, roughness and slope are not covered.",
    rationale: "Elevation affects descent and landing and how plausible a location is as a Mars landing site or base.",
  },
  {
    id: "bedforms",
    name: "Bedform size and spacing",
    short: "Bedforms",
    category: "terrain",
    rule: { type: "basic" },
    parts: [
      { name: "Bedform size / spacing", rule: { type: "basic" } },
    ],
    measures: ["Bedform size and spacing"],
    earth: ["Sentinel-2 (not loaded yet)", "Landsat (not loaded yet)"],
    mars: ["HiRISE (not loaded yet)", "CTX (not loaded yet)"],
    note: "No data is loaded for either planet yet, so this criterion is not included in the score. Some large Mars ripples have no Earth equivalent.",
    rationale: "Wind-driven dunes and ripples can wear a rover out and cut the solar irradiance reaching its panels.",
  },
  {
    id: "caves",
    name: "Caves",
    short: "Caves",
    category: "terrain",
    rule: { type: "basicLog" },
    parts: [
      { name: "Skylight / pit presence", rule: { type: "match" } },
      { name: "Tube diameter", rule: { type: "basicLog" } },
    ],
    measures: ["Skylight / pit presence", "Tube diameter"],
    earth: ["No global Earth cave dataset is loaded (ASU Lava Tube Database, Ape Cave and similar are site catalogues)"],
    mars: ["USGS MGC3 cave catalog"],
    note: "Not scored for Earth, which has no continuous cave data here. Mars lava tubes are 10–100× wider, so diameters would be compared on a log scale.",
    rationale: "Subsurface caves (compared by skylight or pit presence and relative tube diameter) shelter people and equipment from radiation and temperature extremes.",
    // Earth lava-tube databases cluster around volcanic provinces; Mars MGC3 is concentrated
    // along the Tharsis/Elysium volcanic belt. Boxes are loose envelopes of the catalogs.
    coverage: {
      earth: [
        { latMin: 18, latMax: 23, lonMin: -161, lonMax: -154 },  // Hawaii
        { latMin: 32, latMax: 50, lonMin: -125, lonMax: -108 },  // US Cascades + Idaho/NM lava fields
        { latMin: 63, latMax: 67, lonMin: -25, lonMax: -13 },    // Iceland
        { latMin: 36, latMax: 46, lonMin: 6, lonMax: 16 },       // Italy (Etna, Monte Intraleo)
        { latMin: -1, latMax: 1, lonMin: -92, lonMax: -89 },     // Galapagos
        { latMin: 27, latMax: 30, lonMin: -19, lonMax: -13 },    // Canary Islands
        { latMin: -28, latMax: -26, lonMin: -110, lonMax: -108 },// Easter Island
        { latMin: -5, latMax: 5, lonMin: 34, lonMax: 42 },       // Kenya rift
      ],
      mars: [{ latMin: -30, latMax: 40, lonMin: -180, lonMax: 180 }],
    },
  },
  {
    id: "temperature",
    name: "Temperature",
    short: "Temperature",
    category: "climate",
    // Real data: temperature value is mean_temperature_k in Kelvin (data/parsed/
    // *.csv → tools/csv_to_ui_json.mjs). 10 K is the per-part Mean scale used
    // by analog_scoring.py.
    rule: { type: "gap", scale: 10, unit: "K" },
    parts: [
      { key: "temperature", name: "Mean temperature", rule: { type: "gap", scale: 10, unit: "K" } },
      { key: "temperature_min", name: "Annual minimum", rule: { type: "gap", scale: 15, unit: "K" } },
      { key: "temperature_range", name: "Diurnal range", rule: { type: "gap", scale: 27.5, unit: "K" } },
    ],
    measures: ["Mean", "Annual minimum", "Diurnal range"],
    earth: ["NASA POWER 2 m air temperature (monthly climatology)"],
    mars: ["Mars Climate Sounder (mean)", "Mars Climate Database snapshots (annual minimum, diurnal range)"],
    note: "Compared in Kelvin. Earth minimum and range come from monthly means of daily extremes; Mars minimum and range come from 4 seasons × 4 local times, so Mars extremes are approximate.",
    rationale: "Temperature affects battery health and material stress, and shapes the design and materials of rovers, space suits, landing equipment and rocket modules.",
  },
  {
    id: "aridity",
    name: "Aridity and water availability",
    short: "Aridity",
    category: "climate",
    rule: { type: "basicOrFraction" },
    parts: [
      { name: "Aridity (water vapor column)", rule: { type: "basicOrFraction" } },
      { name: "Vegetation (NDVI)", rule: { type: "basic" }, scored: false },
    ],
    measures: ["Water vapor column", "Vegetation (NDVI)"],
    earth: ["ERA5 2 m dewpoint, converted to a water vapour column (Reitan 1963 estimate)"],
    mars: ["Mars Climate Database (MCD)"],
    note: "Only the water vapour column is scored (kg/m²). Mars columns are about 1000× smaller than Earth's, so scores are near 0 everywhere and this criterion gets little weight. Vegetation is not covered.",
    rationale: "Aridity (biological habitability) limits where microbes and simple organisms can survive, and simulating it helps us understand Mars’s climate.",
  },
  {
    id: "dust",
    name: "Dust concentration",
    short: "Dust",
    category: "climate",
    rule: { type: "basic" },
    parts: [
      { name: "Column dust optical depth", rule: { type: "basic" } },
    ],
    measures: ["Column dust optical depth"],
    earth: ["MERRA-2 dust extinction optical depth, 550 nm (2020 monthly means), divided by 2"],
    mars: ["Montabone dust climatology (MCS-based)"],
    note: "Mars values are infrared optical depth; Earth values are visible (550 nm) depth divided by an assumed factor of 2 to approximate the infrared depth.",
    rationale: "Airborne dust cuts the light reaching solar panels, abrades equipment and limits visibility.",
  },
  {
    id: "ice",
    name: "Ice and permafrost",
    short: "Ice",
    category: "water",
    rule: { type: "fraction" },
    parts: [
      { name: "Ice consistency", rule: { type: "fraction" } },
    ],
    measures: ["Ice consistency (upper ~1 m)"],
    earth: ["ESA CCI Permafrost fraction (25–85°N)", "Gruber 2012 permafrost zonation index (elsewhere, 60°S–90°N)"],
    mars: ["Odyssey GRS neutron and hydrogen maps"],
    note: "Both sides are on a 0–1 scale but measure different things: Mars is GRS water content, Earth is permafrost fraction or likelihood. Antarctica (south of 60°S) is not covered.",
    rationale: "Buried ice is a key source of drinking water, oxygen and fuel, all needed to start a Mars colony.",
    // ESA CCI covers 25-85 N and the Gruber index 60 S-90 N, so Earth coverage is 60 S-90 N.
    // The Mars GRS maps are global in principle but only have values between about 60 S and 60 N.
    coverage: { earth: [{ latMin: -60, latMax: 90 }], mars: "global" },
  },
  {
    id: "salts",
    name: "Salt deliquescence potential",
    short: "Salts",
    category: "water",
    rule: { type: "fraction" },
    parts: [
      { key: "salts_ca", name: "Ca(ClO₄)₂ (fraction of time above deliquescence)", rule: { type: "fraction" } },
      { key: "salts_mg", name: "Mg(ClO₄)₂ (fraction of time above deliquescence)", rule: { type: "fraction" } },
      { key: "salts_na", name: "NaClO₄ (fraction of time above deliquescence)", rule: { type: "fraction" } },
    ],
    measures: ["Perchlorate salts, compared one salt at a time"],
    earth: ["ERA5 hourly relative humidity and temperature"],
    mars: ["Mars Climate Database (MCD)"],
    note: "Fraction of time above each salt's deliquescence point; each salt is compared only with the same salt and the criterion is the mean of the three.",
    rationale: "Perchlorate salts pull moisture from the air to form liquid brine, one way to obtain liquid water at the surface of Mars. The measure is how often a place is humid and cold enough for each salt to absorb water.",
  },
  {
    id: "periglacial",
    name: "Periglacial landform area",
    short: "Periglacial",
    category: "water",
    rule: { type: "fraction" },
    parts: [
      { name: "Periglacial landform area (fraction of cell)", rule: { type: "fraction" } },
    ],
    measures: ["Periglacial landform area"],
    earth: ["ESA CCI Permafrost fraction (stand-in; ice-wedge polygon data is not loaded yet)"],
    mars: ["Global map of gullied hillslopes (Noblet et al.)"],
    note: "The Earth value is the same permafrost fraction used for ice, so the two criteria move together on Earth. Mars gullied terrain occurs only at 26–83°S and 28–76°N.",
    rationale: "Patterned ground and similar landforms show that ice in the soil has frozen and thawed, which helps locate ground ice.",
    coverage: {
      earth: [{ latMin: 25, latMax: 90 }],
      mars: [{ latMin: 28, latMax: 76 }, { latMin: -83, latMax: -26 }],
    },
  },
  {
    id: "gullies",
    name: "Gully presence",
    short: "Gullies",
    category: "water",
    rule: { type: "match" },
    parts: [
      { name: "Gully presence", rule: { type: "match" } },
    ],
    measures: ["Gully presence"],
    earth: [],
    mars: ["Global map of gullied hillslopes (Noblet et al.)"],
    note: "No Earth gully dataset is loaded, so this criterion is not scored for Earth locations.",
    rationale: "Gullies are a sign of freezing and thawing ice on the ground, which can point to where liquid water or brines occur.",
    coverage: {
      earth: [],
      mars: [{ latMin: 28, latMax: 76 }, { latMin: -83, latMax: -26 }],
    },
  },
];

export const CRITERIA_IDS = CRITERIA.map((c) => c.id);

// What is actually scored for each criterion: its parts that carry a `key` (each with its own value
// and rule), else the single value under the criterion's id. A criterion's similarity is the mean of
// its scored parts that have a value on both sides (see criterionSimilarity in scoring.js).
for (const c of CRITERIA) {
  const keyed = (c.parts || []).filter((p) => p.key);
  c.scoring = keyed.length ? keyed.map((p) => ({ key: p.key, rule: p.rule })) : [{ key: c.id, rule: c.rule }];
}

/** Every key a location's `values` may hold: the criterion ids plus every scored part key. */
export const VALUE_KEYS = [...new Set([...CRITERIA_IDS, ...CRITERIA.flatMap((c) => c.scoring.map((p) => p.key))])];

export const categoryOf = (criterion) => CATEGORIES.find((c) => c.id === criterion.category);

/**
 * Whether a side ("earth" / "mars") of a criterion's dataset actually covers
 * (lat, lon). A criterion with no `coverage` field, or coverage set to
 * "global" / missing for that side, is treated as globally valid. Coverage is
 * given as either the string "global" or a list of lat/lon boxes; longitudes
 * are optional (missing = full 360°) and the box is inclusive on all edges.
 */
export function inCoverage(criterion, side, lat, lon) {
  const cov = criterion.coverage?.[side];
  if (!cov || cov === "global") return true;
  const nlon = ((((lon ?? 0) + 180) % 360) + 360) % 360 - 180;
  return cov.some((b) => {
    if (lat < b.latMin || lat > b.latMax) return false;
    if (b.lonMin == null || b.lonMax == null) return true;
    // Boxes that wrap the antimeridian: lonMin > lonMax.
    return b.lonMin <= b.lonMax
      ? nlon >= b.lonMin && nlon <= b.lonMax
      : nlon >= b.lonMin || nlon <= b.lonMax;
  });
}

// Slider presets (importance 0-1), in CRITERIA order.
// Order: the 12 criteria in CRITERIA order (rocks, chemistry, topography, bedforms, caves, temperature, aridity, dust, ice, salts, periglacial, gullies)
export const PRESETS = {
  Balanced:          [0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5],
  "Rover mobility":  [0.4, 0.4, 1.0, 0.6, 0.1, 0.6, 0.2, 0.4, 0.2, 0.1, 0.3, 0.3],
  Astrobiology:      [0.9, 0.9, 0.2, 0.1, 0.6, 0.5, 1.0, 0.3, 0.7, 0.9, 0.6, 0.6],
  "Habitat / base":  [0.4, 0.4, 0.7, 0.3, 1.0, 0.9, 0.4, 0.6, 1.0, 0.4, 0.5, 0.5],
};

// Relative cost of scoring one criterion on one full-resolution cell. Used by
// analog-search.js to order criteria cheap-first during staged scoring (so
// expensive datasets only get opened for cells that still have a chance of
// landing in the top-K). Mirrors CRITERION_COST in analog_search.py.
export const CRITERION_COST = {
  rocks: 3,
  chemistry: 3,
  topography: 1,
  bedforms: 3,
  caves: 5,
  temperature: 1,
  aridity: 1,
  dust: 1,
  ice: 2,
  salts: 3,
  periglacial: 5,
  gullies: 1,
};

// Hard filters: criterion id -> minimum similarity in [0, 1]. A cell is
// dropped by the search when that criterion is missing or scores below the
// minimum. Empty by default; the UI can override per-mission or per-session.
// Mirrors HARD_FILTERS in analog_search.py.
export const HARD_FILTERS = {};
