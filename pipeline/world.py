"""Gothic religious buildings outside France, from Wikidata.

    python pipeline/world.py fetch      # download (about 5 minutes), whatever is missing
    python pipeline/world.py refresh    # download everything again

Selection: an item whose architectural style (P149) is Gothic or a sub-style of it (P279* Q176483), whose
type (P31) is a religious building (P279* Q24398318), and whose country (P17) is not France (France comes
from Mérimée, see build.py). Items whose earliest inception is after ERA_END are left out: Gothic style on a
building begun after 1600 is nearly always Gothic Revival tagged loosely.

Raw files, in the raw folder:
  wd_world_ids.json        SPARQL result: item, country
  wd_world_entities.json   {qid: compact entity} for the selected items
  wd_world_labels.json     {qid: {"en": label, "P131": [parents], "P17": [...]}} for every item they point to
National registers (registers.py) join on the external ids kept here.
"""
import collections, json, re, sys, time, urllib.parse
from common import RAW, http

SPARQL = "https://query.wikidata.org/sparql"
API = "https://www.wikidata.org/w/api.php"
LANGS = ["en", "de", "es", "it", "nl", "cs", "pl", "sk", "pt", "ca", "hu", "sv", "da", "hr", "sl", "ro", "lt", "lv", "et", "fi", "fr"]
IDS_Q = """SELECT DISTINCT ?item ?country WHERE {
  ?style wdt:P279* wd:Q176483 .
  ?item wdt:P149 ?style ; wdt:P17 ?country ; wdt:P31 ?type .
  ?type wdt:P279* wd:Q24398318 .
  FILTER(?country != wd:Q142)
}"""
KEEP = {"P17", "P31", "P149", "P625", "P571", "P131", "P18", "P373", "P1435", "P84", "P140", "P708", "P5816", "P576"}


def qid(uri):
    return uri.rsplit("/", 1)[1]


def entities(ids, props="labels|claims|sitelinks", langs=LANGS):
    """Yield (qid, entity) for ids, 50 per API call."""
    ids = list(ids)
    for i in range(0, len(ids), 50):
        q = {"action": "wbgetentities", "format": "json", "props": props, "languages": "|".join(langs),
             "sitefilter": "enwiki", "ids": "|".join(ids[i:i + 50])}
        body = http(API + "?" + urllib.parse.urlencode(q))
        yield from json.loads(body)["entities"].items()
        if i // 50 % 20 == 19:
            print(f"  {i + 50}/{len(ids)}", flush=True)
        time.sleep(0.3)


def snak_value(s):
    dv = s.get("mainsnak", {}).get("datavalue")
    if not dv:
        return None
    v, t = dv["value"], dv["type"]
    if t == "wikibase-entityid":
        return v["id"]
    if t == "globecoordinate":
        return [round(v["latitude"], 5), round(v["longitude"], 5)]
    if t == "time":
        return {"time": v["time"], "precision": v["precision"]}
    return v


def compact(e):
    """Keep labels, selected claims (with start-time qualifiers for designations) and every external id."""
    out = {"labels": {k: v["value"] for k, v in e.get("labels", {}).items()}, "claims": {}, "ext": {},
           "enwiki": (e.get("sitelinks", {}).get("enwiki") or {}).get("title")}
    for p, claims in e.get("claims", {}).items():
        claims = [c for c in claims if c.get("rank") != "deprecated"]
        if p in KEEP:
            vals = []
            for c in claims:
                v = snak_value(c)
                if v is None:
                    continue
                if p == "P1435":
                    start = (c.get("qualifiers", {}).get("P580") or [{}])[0].get("datavalue", {}).get("value", {}).get("time")
                    v = {"id": v, "since": start}
                vals.append(v)
            if vals:
                out["claims"][p] = vals
        elif claims and claims[0].get("mainsnak", {}).get("datatype") == "external-id":
            out["ext"][p] = [snak_value(c) for c in claims if snak_value(c)]
    return out


def fetch(refresh=False):
    RAW.mkdir(parents=True, exist_ok=True)
    p_ids, p_ent, p_lab = RAW / "wd_world_ids.json", RAW / "wd_world_entities.json", RAW / "wd_world_labels.json"
    if refresh or not p_ids.exists():
        print("Wikidata: Gothic religious buildings outside France", flush=True)
        http(SPARQL + "?" + urllib.parse.urlencode({"query": IDS_Q}), p_ids, accept="application/sparql-results+json")
    rows = json.load(open(p_ids, encoding="utf-8"))["results"]["bindings"]
    ids = sorted({qid(r["item"]["value"]) for r in rows}, key=lambda q: int(q[1:]))
    print(f"  {len(ids)} items", flush=True)
    if refresh or not p_ent.exists():
        ent = {q: compact(e) for q, e in entities(ids) if "missing" not in e}
        json.dump(ent, open(p_ent, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    ent = json.load(open(p_ent, encoding="utf-8"))
    # Labels for everything the items point to; places also keep their own P131/P17 so the build can
    # climb from a town to its region. Only labels not yet in the file are fetched, unless refreshing.
    labels = {} if refresh or not p_lab.exists() else json.load(open(p_lab, encoding="utf-8"))
    todo, depth = set(), 0
    for e in ent.values():
        for p in ("P17", "P31", "P149", "P131", "P1435", "P140", "P708", "P5816", "P84"):
            todo |= {v["id"] if isinstance(v, dict) else v for v in e["claims"].get(p, [])}
    todo -= labels.keys()
    if todo:
        while todo and depth < 6:
            print(f"Wikidata labels, level {depth}: {len(todo)}", flush=True)
            nxt = set()
            for q, e in entities(sorted(todo), props="labels|claims", langs=["en", "mul"]):
                if "missing" in e:
                    continue
                lab = e.get("labels", {})
                cl = {p: [v for v in (snak_value(c) for c in e.get("claims", {}).get(p, []) if c.get("rank") != "deprecated") if isinstance(v, str)]
                      for p in ("P131", "P17", "P31")}
                labels[q] = {"en": (lab.get("en") or lab.get("mul") or {}).get("value"), **{p: v for p, v in cl.items() if v}}
                nxt |= set(cl.get("P131", [])) | set(cl.get("P31", [])[:1])
            todo = nxt - labels.keys(); depth += 1
        json.dump(labels, open(p_lab, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    json.dump({"fetched": time.strftime("%Y-%m-%d")}, open(RAW / "wd_world_fetched.json", "w"))


LANG_OF = {  # country -> language of the local name shown first on the page
    "Q183": "de", "Q40": "de", "Q39": "de", "Q29": "es", "Q38": "it", "Q55": "nl", "Q31": "nl", "Q213": "cs", "Q36": "pl",
    "Q214": "sk", "Q45": "pt", "Q28": "hu", "Q34": "sv", "Q35": "da", "Q224": "hr", "Q215": "sl", "Q218": "ro", "Q37": "lt",
    "Q211": "lv", "Q191": "et", "Q33": "fi", "Q32": "fr", "Q233": "en", "Q145": "en", "Q27": "en",
}
TYPE_WORDS = [  # English words in the P31 label -> atlas type; first match wins
    ("cathedral", "cathedral"), ("collegiate", "collegiate church"), ("basilica", "basilica"), ("abbey church", "abbey church"),
    ("abbey", "abbey"), ("priory", "priory"), ("charterhouse", "charterhouse"), ("monastery", "monastery"), ("friary", "convent"),
    ("convent", "convent"), ("nunnery", "convent"), ("commandery", "commandery"), ("cloister", "cloister"), ("synagogue", "synagogue"),
    ("mosque", "mosque"), ("chapel", "chapel"), ("oratory", "oratory"), ("church", "church"), ("minster", "church"), ("kirk", "church"),
]
BOX = (-25.0, 27.0, 45.0, 72.0)  # lon/lat: Europe and the eastern Mediterranean (Cyprus, the crusader Levant)
SAME_AS = {"Q23681": "Q229"}  # Northern Cyprus -> Cyprus, the internationally recognised state
WORLD_HERITAGE = {"Q9259", "Q17278671"}  # World Heritage Site; component of a World Heritage Site


def year_of(t):
    m = re.match(r"([+-])0*(\d+)-", t["time"])
    return (int(m[2]) * (-1 if m[1] == "-" else 1)) if m else None


def th(n):
    return f"{n}{'th' if 10 < n % 100 < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def span(t):
    """Wikidata time -> (from, to, label, precision) for century, decade or year precision, else None."""
    y, p = year_of(t), t["precision"]
    if y is None or p < 7:
        return None
    if p == 7:
        c = (y - 1) // 100 + 1
        return ((c - 1) * 100 + 1, c * 100, f"{th(c)} century", "century")
    if p == 8:
        return (y // 10 * 10, y // 10 * 10 + 9, f"{y // 10 * 10}s", "decade")
    return (y, y, str(y), "year")


def load(gothic_styles, era=(1140, 1600)):
    """Building records in the same shape as build.load_merimee, keyed by Wikidata id.
    gothic_styles: {qid: English label} of Gothic styles (from the France fetch)."""
    ent = json.load(open(RAW / "wd_world_entities.json", encoding="utf-8"))
    lab = json.load(open(RAW / "wd_world_labels.json", encoding="utf-8"))
    L = lambda q: (lab.get(q) or {}).get("en") or q
    out, dropped = {}, collections.Counter()
    # P17 often lists former states too (Kingdom of Sardinia, Habsburg Netherlands); the present-day country is
    # the one most used across the selection.
    used = collections.Counter(v for e in ent.values() for v in e["claims"].get("P17", []))
    for q, e in ent.items():
        c = e["claims"]
        country = max(c.get("P17") or [None], key=lambda v: used[v] if v else -1)
        country = SAME_AS.get(country, country)
        if not country or country == "Q142":
            continue
        styles = [gothic_styles[s] for s in c.get("P149", []) if s in gothic_styles]
        if not styles:
            continue
        type_labels = [L(t).lower() for t in c.get("P31", [])]
        typ = next((t for w, t in TYPE_WORDS for tl in type_labels if w in tl), "religious building")
        spans = sorted(filter(None, (span(t) for t in c.get("P571", []))))
        if spans and spans[0][0] > era[1]:
            dropped["begun after %d" % era[1]] += 1; continue
        camps = [{"from": s[0], "to": s[1], "label": s[2], "precision": s[3], "role": "inception", "fr": None} for s in spans[:1]]
        gothic = [k for k in camps if era[0] <= k["from"] and k["to"] <= era[1]]
        # Place: first P131 is the town; climb P131 to the highest unit below the country for the region.
        chain, cur = [], (c.get("P131") or [None])[0]
        while cur and cur not in chain and len(chain) < 8:
            if cur in used:  # reached a country: a present-day one outranks a former state given in P17
                if used[cur] > used[country]:
                    country = cur
                break
            chain.append(cur); cur = ((lab.get(cur) or {}).get("P131") or [None])[0]
        names = e["labels"]
        local = names.get(LANG_OF.get(country, "en")) or names.get("en") or next(iter(names.values()), q)
        local = re.sub(r"^Category:", "", local)
        designations = [{"id": d["id"], "label": L(d["id"]), "since": year_of({"time": d["since"]}) if d.get("since") else None}
                        for d in c.get("P1435", [])]
        since = [d["since"] for d in designations if d["since"]]
        coord = (c.get("P625") or [[None, None]])[0]
        img = (c.get("P18") or [None])[0]
        b = {
            "id": q, "country": L(country), "country_q": country, "name": local[:1].upper() + local[1:], "type": typ,
            "denomination": [L(t) for t in c.get("P31", [])], "denomination_en": [L(t) for t in c.get("P31", [])],
            "commune": L(chain[0]) if chain else "", "insee": "", "dept": "", "dept_name": L(chain[-2]) if len(chain) > 2 else (L(chain[-1]) if chain else ""),
            "region": L(chain[-1]) if chain else L(country), "address": "", "lat": coord[0], "lon": coord[1],
            "level": "confirmed", "styles": styles, "campaigns": camps,
            "first": min((k["from"] for k in gothic), default=None), "first_label": gothic[0]["label"] if gothic else None,
            "dated_years": [], "historique": "", "description": "", "authors": [L(a) for a in c.get("P84", [])],
            "protection": [], "designations": designations, "protection_note": "",
            "world_heritage": any(d["id"] in WORLD_HERITAGE for d in designations),
            "ownership": "", "ownership_en": "", "decor": [], "merimee_updated": None, "inventaire": [],
            "wikidata": q, "objects": None, "photos": None, "name_en": names.get("en"), "commons": (c.get("P373") or [None])[0],
            "image_file": img,
            "enwiki": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(e["enwiki"].replace(" ", "_")) if e.get("enwiki") else None,
            "frwiki": None, "wd_inception": year_of(c["P571"][0]) if c.get("P571") else None,
            "religion": L(c["P140"][0]) if c.get("P140") else None, "diocese": L(c["P708"][0]) if c.get("P708") else None,
            "protected_since": min(since) if since else None, "ext": e["ext"],
        }
        out[q] = b
    # Medieval Gothic was built in Europe and the crusader states; a Gothic style elsewhere (the Americas, India,
    # Australia...) is Gothic Revival. Keep what lies in BOX; an item without coordinates is kept when its country
    # has located buildings inside BOX.
    inside = lambda b: BOX[1] <= b["lat"] <= BOX[3] and BOX[0] <= b["lon"] <= BOX[2]
    home = {b["country_q"] for b in out.values() if b["lat"] is not None and inside(b)}
    for q, b in list(out.items()):
        if (b["lat"] is not None and not inside(b)) or (b["lat"] is None and b["country_q"] not in home):
            del out[q]; dropped["outside Europe and the Mediterranean"] += 1
        elif b["lat"] is None:
            dropped["no coordinates (kept)"] += 1
    return out, dropped


if __name__ == "__main__":
    cmd = (sys.argv[1:] or ["fetch"])[0]
    fetch(refresh=cmd == "refresh")
