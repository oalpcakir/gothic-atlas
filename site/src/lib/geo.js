// Small static maps drawn at build time: a country's outline (Natural Earth) and its buildings as points.
import fs from "node:fs";
import path from "node:path";
import { centuryOf } from "./data.js";

const NE_NAME = { "Czech Republic": "Czechia", "Bosnia and Herzegovina": "Bosnia and Herz.", "Faroe Islands": "Faeroe Is.", "Vatican City": "Vatican" };
let ne;
function outlines() {
  if (!ne) ne = JSON.parse(fs.readFileSync(path.join(process.cwd(), "public", "data", "europe-countries.geojson"), "utf8")).features;
  return ne;
}
export const outlineOf = (country) => outlines().find((f) => f.properties.name === (NE_NAME[country] || country)) || null;

// Box around the bulk of the points (2nd to 98th percentile, padded), so a stray overseas item does not shrink the map.
function bounds(points) {
  const q = (arr, p) => arr[Math.min(arr.length - 1, Math.max(0, Math.floor(p * (arr.length - 1))))];
  const lons = points.map((p) => p[0]).sort((a, b) => a - b), lats = points.map((p) => p[1]).sort((a, b) => a - b);
  const lo = [q(lons, 0.02), q(lats, 0.02)], hi = [q(lons, 0.98), q(lats, 0.98)];
  const padX = Math.max(0.4, (hi[0] - lo[0]) * 0.12), padY = Math.max(0.3, (hi[1] - lo[1]) * 0.12);
  return [lo[0] - padX, lo[1] - padY, hi[0] + padX, hi[1] + padY];
}

/** SVG markup string for a country map. width fixed, height from the box's proportions. */
export function countryMap(country, buildings, { width = 640 } = {}) {
  const pts = buildings.filter((b) => b.lat != null).map((b) => [b.lon, b.lat, b.first]);
  if (!pts.length) return null;
  const f = outlineOf(country);
  let [x0, y0, x1, y1] = bounds(pts);
  const K = Math.cos((((y0 + y1) / 2) * Math.PI) / 180);
  const s = width / ((x1 - x0) * K);
  const height = Math.round((y1 - y0) * s);
  const P = (lon, lat) => [((lon - x0) * K * s).toFixed(1), ((y1 - lat) * s).toFixed(1)];
  let land = "";
  if (f) {
    const polys = f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates;
    land = polys.map((p) => "M" + p[0].map(([lo, la]) => P(lo, la).join(",")).join("L") + "Z").join("");
  }
  const groups = {};
  for (const [lon, lat, first] of pts) {
    if (lon < x0 || lon > x1 || lat < y0 || lat > y1) continue;
    const [x, y] = P(lon, lat);
    const k = first ? centuryOf(first) : 0;
    (groups[k] ??= []).push(`M${x} ${y}h3.4v3.4h-3.4z`);
  }
  const paths = Object.entries(groups).map(([k, d]) =>
    `<path d="${d.join("")}" fill="${k === "0" ? "var(--undated)" : `var(--c${k})`}" ${k === "0" ? 'opacity="0.6"' : ""} transform="translate(-1.7 -1.7)"/>`).join("");
  return `<svg viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" role="img" aria-label="Map of ${country} with one mark per building, coloured by century">
${land ? `<path d="${land}" fill="var(--surface)" stroke="var(--line)" stroke-width="1"/>` : ""}${paths}</svg>`;
}
