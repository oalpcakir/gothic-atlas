// Compact point list for the home page map: [lon*100, lat*100, first Gothic-era year or 0] per located building.
import { load } from "../../lib/data.js";

export function GET() {
  const pts = [];
  for (const b of load().buildings) {
    if (b.lat == null) continue;
    pts.push(Math.round(b.lon * 100), Math.round(b.lat * 100), b.first || 0);
  }
  return new Response(JSON.stringify(pts), { headers: { "Content-Type": "application/json" } });
}
