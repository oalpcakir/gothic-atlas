// Loads the compiled dataset once per build and exposes helpers shared by all pages.
import fs from "node:fs";
import path from "node:path";

const ROOT = process.cwd(); // the site/ folder
let cache;
export function load() {
  if (!cache) {
    const raw = JSON.parse(fs.readFileSync(path.join(ROOT, "..", "data", "buildings.json"), "utf8"));
    cache = { meta: raw.meta, buildings: raw.buildings, byId: new Map(raw.buildings.map((b) => [b.id, b])) };
  }
  return cache;
}

export const href = (b) => `/buildings/${(b.id ?? b).toLowerCase()}/`;
export const fmt = (n) => (n ?? 0).toLocaleString("en-GB");
export const place = (b) => `${b.commune}, ${b.dept_name}`;

// One hue per century of the first Gothic-era campaign, taken from stained glass: cobalt, violet, ruby, amber, green.
export const CENTURIES = [
  { c: 12, label: "12th c.", color: "var(--c12)" },
  { c: 13, label: "13th c.", color: "var(--c13)" },
  { c: 14, label: "14th c.", color: "var(--c14)" },
  { c: 15, label: "15th c.", color: "var(--c15)" },
  { c: 16, label: "16th c.", color: "var(--c16)" },
];
export const centuryOf = (year) => (year == null ? null : Math.min(16, Math.max(12, Math.floor((year - 1) / 100) + 1)));

// Plain equirectangular projection scaled at 46.5 N; mainland France and Corsica fit a 420 x 400 box.
const K = 600 / 15.6;
const COS = Math.cos((46.5 * Math.PI) / 180);
export const project = (lon, lat) => [+((lon + 5.4) * COS * K + 8).toFixed(1), +((51.3 - lat) * K + 8).toFixed(1)];
export const MAP_BOX = "0 0 420 400";
export const inFrance = (b) => b.lat != null && b.lat > 41 && b.lat < 51.5 && b.lon > -5.5 && b.lon < 10;

let outline;
export function francePath() {
  if (!outline) {
    const g = JSON.parse(fs.readFileSync(path.join(ROOT, "src", "data", "france-outline.json"), "utf8")).geometry;
    outline = g.coordinates
      .filter((poly) => poly[0].length >= 12)
      .map((poly) => {
        let last = null;
        const pts = [];
        for (const [lon, lat] of poly[0]) {
          const p = project(lon, lat);
          if (last && Math.abs(p[0] - last[0]) + Math.abs(p[1] - last[1]) < 1.2) continue;
          pts.push(p.join(","));
          last = p;
        }
        return "M" + pts.join("L") + "Z";
      })
      .join("");
  }
  return outline;
}

export const SOURCES = {
  M: { name: "Mérimée", long: "Base Mérimée, Ministère de la Culture (Licence Ouverte 2.0)" },
  W: { name: "Wikidata", long: "Wikidata (CC0)" },
  P: { name: "Palissy", long: "Base Palissy, Ministère de la Culture (Licence Ouverte 2.0)" },
  Ph: { name: "Mémoire", long: "Base Mémoire, Médiathèque du patrimoine et de la photographie (metadata under ODbL)" },
  VL: { name: "Inventaris", long: "Inventaris Onroerend Erfgoed, agentschap Onroerend Erfgoed (Flanders Heritage Agency), Modellicentie Gratis Hergebruik v1.0" },
  PL: { name: "NID", long: "Rejestr zabytków nieruchomych, Narodowy Instytut Dziedzictwa, Poland (CC BY 4.0)" },
  HE: { name: "NHLE", long: "National Heritage List for England, © Historic England. Contains public sector information licensed under the Open Government Licence v3.0" },
  OSM: { name: "OSM", long: "© OpenStreetMap contributors, via Nominatim (ODbL): position of the town or village" },
  A: { name: "Atlas", long: "Computed by Gothic Atlas from the sources above" },
};

// Badge key for the national register a building was joined to.
export const REG_SRC = { "Inventaris": "VL", "NID register": "PL", "NHLE": "HE" };

export const TYPE_PLURAL = {
  cathedral: "cathedrals", church: "churches", chapel: "chapels", abbey: "abbeys", "abbey church": "abbey churches",
  priory: "priories", convent: "convents", "collegiate church": "collegiate churches", basilica: "basilicas",
  commandery: "commanderies", charterhouse: "charterhouses", monastery: "monasteries", cloister: "cloisters", oratory: "oratories",
  synagogue: "synagogues", mosque: "mosques", "religious building": "other religious buildings",
};

// ---- Europe-wide helpers (2026 redesign) ----
export const slug = (s) => s.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
// Commons serves standard thumbnail widths; the dataset stores 960 px.
export const thumb = (img, w = 500) => (img?.thumb ? img.thumb.replace(/\/960px-/, `/${w}px-`) : null);
// One-line credit for a Commons photograph.
export const credit = (b) => b.image ? { name: b.name, artist: b.image.artist || "unknown author", licence: b.image.licence, page: b.image.page } : null;

// Score used to pick representative buildings for cards: big churches with a photograph and an article first.
export function fame(b) {
  return (b.image ? 4 : -20) + (b.dossier ? 6 : 0) + (b.world_heritage ? 4 : 0) + (b.enwiki ? 2 : 0)
    + ({ cathedral: 4, basilica: 2, "abbey church": 2, abbey: 1, "collegiate church": 1 }[b.type] || 0)
    + ((b.photos?.count || 0) > 300 ? 2 : 0) + (b.register?.grade === "I" ? 1 : 0);
}

let countriesCache;
export function countries() {
  if (countriesCache) return countriesCache;
  const { buildings } = load();
  const by = new Map();
  for (const b of buildings) {
    let c = by.get(b.country);
    if (!c) by.set(b.country, (c = { name: b.country, slug: slug(b.country), list: [], dated: 0, cent: {}, types: {}, regions: {}, registers: {}, images: 0 }));
    c.list.push(b);
    if (b.first) { c.dated++; const k = centuryOf(b.first); c.cent[k] = (c.cent[k] || 0) + 1; }
    c.types[b.type] = (c.types[b.type] || 0) + 1;
    if (b.region) c.regions[b.region] = (c.regions[b.region] || 0) + 1;
    const r = b.country === "France" ? "Mérimée" : b.register?.short || "Wikidata";
    c.registers[r] = (c.registers[r] || 0) + 1;
    if (b.image) c.images++;
  }
  countriesCache = [...by.values()].sort((a, b) => b.list.length - a.list.length);
  for (const c of countriesCache) {
    c.count = c.list.length;
    c.top = [...c.list].sort((a, b) => fame(b) - fame(a) || (a.first ?? 9999) - (b.first ?? 9999));
    c.cover = c.top.find((b) => b.image);
    c.source = c.name === "France" ? "Mérimée register" : c.registers["NID register"] ? "NID register + Wikidata" : c.registers["Inventaris"] ? "Flemish inventory + Wikidata" : c.registers["NHLE"] ? "Wikidata + NHLE grades" : "Wikidata";
  }
  return countriesCache;
}

// Shares of each century among dated buildings, as [{c, color, label, pct}].
export const centuryShares = (cent, total) => CENTURIES.map((c) => ({ ...c, n: cent[c.c] || 0, pct: total ? ((cent[c.c] || 0) / total) * 100 : 0 }));
