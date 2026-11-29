"""Department boundaries and the outline of France from IGN ADMIN EXPRESS (Licence Ouverte 2.0).

    python pipeline/boundaries.py

Uses the small-scale ("PE") cartographic edition, simplifies it for the web and writes
    site/public/data/france-departements.geojson   departments, for the Atlas map
    site/src/data/france-outline.json               outline of mainland France and Corsica, for small maps
"""
import json
from shapely.geometry import mapping, shape
from shapely.ops import unary_union
from common import RAW, ROOT, http

LAYER = "ADMINEXPRESS-COG-CARTO-PE.2026:departement"
WFS = ("https://data.geopf.fr/wfs/ows?SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature&TYPENAMES={}"
       "&OUTPUTFORMAT=application/json&SRSNAME=EPSG:4326&COUNT=200")
SOURCE = "IGN, ADMIN EXPRESS COG CARTO PE 2026 (Licence Ouverte 2.0)"


def rounded(geom, nd=4):
    g = mapping(geom)
    r = lambda c: [round(c[0], nd), round(c[1], nd)]
    if g["type"] == "Polygon":
        g["coordinates"] = [[r(c) for c in ring] for ring in g["coordinates"]]
    else:
        g["coordinates"] = [[[r(c) for c in ring] for ring in poly] for poly in g["coordinates"]]
    return g


def main():
    data = json.loads(http(WFS.format(LAYER), tries=3, wait=20))
    feats = []
    for f in data["features"]:
        p = f["properties"]
        code = p.get("code_insee") or p.get("insee_dep") or ""
        if len(code) > 2 and not code.startswith("2"):
            continue  # overseas departments (971...) are not drawn
        g = shape(f["geometry"])
        if g.bounds[0] < -6 or g.bounds[2] > 10:
            continue
        feats.append((code, p.get("nom_officiel") or "", g))
    print(len(feats), "mainland departments")
    out = {"type": "FeatureCollection", "source": SOURCE, "features": [
        {"type": "Feature", "properties": {"code": c, "name": n}, "geometry": rounded(g.simplify(0.004, preserve_topology=True))}
        for c, n, g in feats]}
    p = ROOT / "site" / "public" / "data" / "france-departements.geojson"
    json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    outline = unary_union([g.buffer(0.0005) for _, _, g in feats]).simplify(0.01, preserve_topology=True)
    q = ROOT / "site" / "src" / "data" / "france-outline.json"
    json.dump({"type": "Feature", "properties": {"source": SOURCE}, "geometry": rounded(outline, 3)}, open(q, "w", encoding="utf-8"), separators=(",", ":"))
    print(f"{p.name} {p.stat().st_size / 1e3:.0f} KB, {q.name} {q.stat().st_size / 1e3:.0f} KB, outline is {outline.geom_type}")


NE_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_50m_admin_0_countries.geojson"
NE_SOURCE = "Natural Earth 1:50m Admin 0 countries, v5.1.2 (public domain)"
EUROPE = (-25.0, 27.0, 45.0, 72.0)  # lon/lat box drawn on the Atlas map (Canaries to Cyprus, Iceland to Crete)


def europe():
    """Country outlines around Europe from Natural Earth, for the Atlas map: site/public/data/europe-countries.geojson."""
    from shapely.geometry import box
    src = RAW / "naturalearth" / "ne_50m_admin_0_countries.geojson"
    if not src.exists():
        src.parent.mkdir(parents=True, exist_ok=True); http(NE_URL, src)
    clip = box(*EUROPE)
    feats = []
    for f in json.load(open(src, encoding="utf-8"))["features"]:
        g = shape(f["geometry"])
        if not g.intersects(clip):
            continue
        g = g.intersection(clip).simplify(0.02, preserve_topology=True)
        if g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        p = f["properties"]
        feats.append({"type": "Feature", "properties": {"iso": p.get("ISO_A2_EH") or p.get("ISO_A2"), "name": p["NAME"]}, "geometry": rounded(g, 3)})
    p = ROOT / "site" / "public" / "data" / "europe-countries.geojson"
    json.dump({"type": "FeatureCollection", "source": NE_SOURCE, "features": feats}, open(p, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"{p.name}: {len(feats)} countries, {p.stat().st_size / 1e3:.0f} KB")


if __name__ == "__main__":
    import sys
    if "europe" in sys.argv[1:]:
        europe()
    else:
        main(); europe()
