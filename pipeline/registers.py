"""National heritage registers outside France, joined to the Wikidata selection (world.py).

    python pipeline/registers.py fetch      # download whatever is missing (about 20 minutes, polite rates)
    python pipeline/registers.py refresh    # download everything again

Registers used, all openly licensed:
  Flanders  Inventaris Onroerend Erfgoed (Modellicentie Gratis Hergebruik v1.0). Style, type and dating are
            structured: every object styled "gotiek" with a religious type is read.            ADDS + DATES
  Poland    NID register of immovable monuments (CC BY 4.0). Style ("gotycki"), function and dating
            ("XV w.", "4. ćw. XIV w.") are structured columns. The open file has no coordinates: a building
            matched to Wikidata takes Wikidata's position, the others are placed at their town or village
            (OpenStreetMap Nominatim, ODbL) and flagged as approximate.                       ADDS + DATES
  England   National Heritage List for England (Open Government Licence). Grade and listing date
            for buildings already selected from Wikidata.                                      ENRICHES
Joins use the register ids Wikidata stores: P1764 (Flanders), P4115 (Poland, INSPIRE id), P1216 (England).

Raw files, in raw/registers/:
  vl_objects.json   {id: compact Flemish object}
  pl_nid.csv        the NID register export (cp1250, ';')
  pl_places.json    {"town|gmina|powiat|voivodeship": [lat, lon] or null}  Nominatim cache
  nhle.json         {list entry: {name, grade, date}}
  wd_reg_ids.json   {property: {register id: {q, lat, lon, image, enwiki, label_en}}} from Wikidata
"""
import collections, csv, datetime, json, re, sys, time, urllib.parse
from common import RAW, http

REG = RAW / "registers"
VL_API = "https://inventaris.onroerenderfgoed.be/erfgoedobjecten"
VL_GOTHIC = "https://id.erfgoed.net/thesauri/stijlen_en_culturen/4"
PL_CSV = "https://api.dane.gov.pl/resources/2730055,rejestr-zabytkow-nieruchomych-plik-csv/file"
NHLE = ("https://services-eu1.arcgis.com/ZOdPfBS3aqqDYPUQ/arcgis/rest/services/"
        "National_Heritage_List_for_England_NHLE_v02_VIEW/FeatureServer/0/query")
NOMINATIM = "https://nominatim.openstreetmap.org/search"
SPARQL = "https://query.wikidata.org/sparql"
WD_PROPS = {"P1764": "vl", "P4115": "pl", "P1216": "nhle"}

# ---------------------------------------------------------------- fetch


def fetch_flanders(refresh):
    dest = REG / "vl_objects.json"
    have = {} if refresh or not dest.exists() else json.load(open(dest, encoding="utf-8"))
    ids, start = [], 0
    while True:
        import subprocess
        r = subprocess.run(["curl", "-sS", "--fail", "-D", "-", "-A", "GothicAtlas/0.1 (https://gothic.onuralp.co)",
                            "-H", "Accept: application/json", "-H", f"Range: items={start}-{start + 49}", f"{VL_API}?stijl=4"],
                           capture_output=True, check=True)
        head, _, body = r.stdout.partition(b"\r\n\r\n")
        while body.startswith(b"HTTP/"):
            head, _, body = body.partition(b"\r\n\r\n")
        ids += [o["id"] for o in json.loads(body)]
        total = int(re.search(rb"Content-Range: items \d+-\d+/(\d+)", head, re.I)[1])
        start += 50  # the API serves at most 50 items per request
        if start >= total:
            break
        time.sleep(1)
    print(f"Flanders: {len(ids)} objects styled gotiek, {len(set(ids) - set(map(int, have)))} to fetch", flush=True)
    from pyproj import Transformer
    from shapely.geometry import shape
    to_wgs = Transformer.from_crs("EPSG:31370", "EPSG:4326", always_xy=True)
    for n, i in enumerate(sorted(set(ids) - set(map(int, have)))):
        d = json.loads(http(f"{VL_API}/{i}"))
        loc = d.get("locatie") or {}
        lat = lon = None
        if loc.get("contour"):
            c = shape(loc["contour"]).representative_point()
            lon, lat = to_wgs.transform(c.x, c.y)
        have[str(i)] = {
            "id": i, "name": d["naam"], "summary": d.get("korte_beschrijving") or "", "uri": d["uri"],
            "status": (d.get("fysieke_status") or {}).get("naam"),
            "terms": [{"k": t["kenmerk"]["naam"], "label": t["label"], "uri": t["uri"]} for g in d.get("kenmerkgroepen", []) for t in g["thesaurus"]],
            "designations": [{"type": r["aanduidingstype"]["naam"], "from": r.get("geldigheid_start"), "to": r.get("geldigheid_einde"), "protected": r.get("bescherming")}
                             for r in d.get("relaties", []) if (r.get("verwant") or {}).get("naam") == "aanduidingsobjecten" and r.get("aanduidingstype")],
            "gemeente": loc.get("gemeente"), "deelgemeente": loc.get("deelgemeente"), "provincie": loc.get("provincie"),
            "address": loc.get("omschrijving"), "lat": round(lat, 5) if lat else None, "lon": round(lon, 5) if lon else None,
        }
        if n % 50 == 49:
            print(f"  {n + 1}", flush=True)
            json.dump(have, open(dest, "w", encoding="utf-8"), ensure_ascii=False)
        time.sleep(0.5)
    json.dump(have, open(dest, "w", encoding="utf-8"), ensure_ascii=False)


def fetch_wikidata_ids(refresh, needed):
    """Register id -> Wikidata item (position, image, English label and article) for the ids we use.
    needed: {property: set of register ids}. Asked 150 ids at a time with VALUES, so each query stays small."""
    dest = REG / "wd_reg_ids.json"
    out = {} if refresh or not dest.exists() else json.load(open(dest, encoding="utf-8"))
    for prop, ids in needed.items():
        m = out.setdefault(prop, {})
        done = set(m) | set(out.get("_missing_" + prop, []))
        todo = sorted(set(ids) - done)
        print(f"Wikidata ids {prop}: {len(todo)} to look up", flush=True)
        for i in range(0, len(todo), 150):
            chunk = todo[i:i + 150]
            vals = " ".join(json.dumps(v) for v in chunk)
            q = f"""SELECT ?item ?id ?c ?img ?l ?w WHERE {{ VALUES ?id {{ {vals} }} ?item wdt:{prop} ?id .
              OPTIONAL {{ ?item wdt:P625 ?c }} OPTIONAL {{ ?item wdt:P18 ?img }}
              OPTIONAL {{ ?item rdfs:label ?l FILTER(LANG(?l)="en") }}
              OPTIONAL {{ ?w schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> }} }}"""
            rows = json.loads(http(SPARQL, accept="application/sparql-results+json", data={"query": q}))["results"]["bindings"]
            for r in rows:
                v = {k: x["value"] for k, x in r.items()}
                e = m.setdefault(v["id"], {"q": v["item"].rsplit("/", 1)[1]})
                if "c" in v and "lat" not in e:
                    pt = re.match(r"Point\(([-\d.eE]+) ([-\d.eE]+)\)", v["c"])
                    if pt:
                        e["lon"], e["lat"] = round(float(pt[1]), 5), round(float(pt[2]), 5)
                if "img" in v:
                    e.setdefault("image", urllib.parse.unquote(v["img"].rsplit("/", 1)[1]))
                if "l" in v:
                    e.setdefault("label_en", v["l"])
                if "w" in v:
                    e.setdefault("enwiki", v["w"])
            out.setdefault("_missing_" + prop, []).extend(c for c in chunk if c not in m)
            json.dump(out, open(dest, "w", encoding="utf-8"), ensure_ascii=False)
            time.sleep(2)
        print(f"  {len(m)} found", flush=True)


def fetch_nhle(refresh, entries):
    dest = REG / "nhle.json"
    have = {} if refresh or not dest.exists() else json.load(open(dest, encoding="utf-8"))
    todo = sorted({e for e in entries if e.isdigit()} - have.keys(), key=int)
    print(f"NHLE: {len(todo)} list entries to fetch", flush=True)
    for i in range(0, len(todo), 100):
        chunk = todo[i:i + 100]
        q = {"where": f"ListEntry IN ({','.join(chunk)})", "outFields": "ListEntry,Name,Grade,ListDate", "returnGeometry": "false", "f": "json"}
        for f in json.loads(http(NHLE + "?" + urllib.parse.urlencode(q)))["features"]:
            a = f["attributes"]
            have[str(a["ListEntry"])] = {"name": a["Name"], "grade": a["Grade"],
                                         "date": (datetime.datetime(1970, 1, 1) + datetime.timedelta(milliseconds=a["ListDate"])).strftime("%Y-%m-%d") if a.get("ListDate") else None}
        for e in chunk:
            have.setdefault(e, None)
        time.sleep(1)
    json.dump(have, open(dest, "w", encoding="utf-8"), ensure_ascii=False)


def fetch_pl_places(refresh, rows, ids):
    """Town or village position for Polish buildings that Wikidata cannot place. Nominatim: one request a second."""
    dest = REG / "pl_places.json"
    have = {} if refresh or not dest.exists() else json.load(open(dest, encoding="utf-8"))
    todo = sorted({place_key(r) for r in rows if not (ids.get(r["INSPIRE_ID"]) or {}).get("lat")} - have.keys())
    print(f"Poland: {len(todo)} towns and villages to place", flush=True)
    for n, k in enumerate(todo):
        town, gmina, powiat, woj = k.split("|")
        hit = None
        for q in ({"city": town, "county": powiat, "state": woj + " voivodeship"}, {"q": f"{town}, gmina {gmina}, {woj}"}, {"q": f"{town}, {woj}"}):
            res = json.loads(http(NOMINATIM + "?" + urllib.parse.urlencode({**q, "country": "Poland", "format": "json", "limit": 1} if "city" in q
                                                                          else {**q, "countrycodes": "pl", "format": "json", "limit": 1})))
            time.sleep(1.1)
            if res:
                hit = [round(float(res[0]["lat"]), 5), round(float(res[0]["lon"]), 5)]; break
        have[k] = hit
        if n % 50 == 49:
            print(f"  {n + 1}", flush=True)
            json.dump(have, open(dest, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(have, open(dest, "w", encoding="utf-8"), ensure_ascii=False)


def fetch(refresh=False):
    REG.mkdir(parents=True, exist_ok=True)
    if refresh or not (REG / "pl_nid.csv").exists():
        print("Poland: NID register", flush=True); http(PL_CSV, REG / "pl_nid.csv")
    fetch_flanders(refresh)
    ent = json.load(open(RAW / "wd_world_entities.json", encoding="utf-8"))
    fetch_wikidata_ids(refresh, {"P1764": set(json.load(open(REG / "vl_objects.json", encoding="utf-8"))),
                                 "P4115": {r["INSPIRE_ID"].strip() for r in pl_rows()}})
    fetch_nhle(refresh, {v for e in ent.values() for v in e["ext"].get("P1216", [])})
    ids = json.load(open(REG / "wd_reg_ids.json", encoding="utf-8"))["P4115"]
    fetch_pl_places(refresh, pl_rows(), ids)
    json.dump({"fetched": time.strftime("%Y-%m-%d")}, open(REG / "fetched.json", "w"))

# ---------------------------------------------------------------- compile

ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12,
         "XIII": 13, "XIV": 14, "XV": 15, "XVI": 16, "XVII": 17, "XVIII": 18, "XIX": 19, "XX": 20, "XXI": 21}


def th(n):
    return f"{n}{'th' if 10 < n % 100 < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def century_span(c, part=None):
    """(from, to, English label, precision) for century c, optionally narrowed to a quarter/half/third/turn."""
    b = (c - 1) * 100
    if part is None:
        return (b + 1, b + 100, f"{th(c)} century", "century")
    kind, k = part
    if kind == "quarter":
        return (b + (k - 1) * 25 + 1, b + k * 25, f"{['1st', '2nd', '3rd', '4th'][k - 1]} quarter of the {th(c)} century", "quarter")
    if kind == "half":
        return (b + (k - 1) * 50 + 1, b + k * 50, f"{['1st', '2nd'][k - 1]} half of the {th(c)} century", "half")
    if kind == "third":
        return (b + (k - 1) * 33 + 1, b + min(k * 33 + (k == 3), 100), f"{['1st', '2nd', '3rd'][k - 1]} third of the {th(c)} century", "third")
    if kind == "mid":
        return (b + 41, b + 60, f"middle of the {th(c)} century", "mid")
    if kind == "early":
        return (b + 1, b + 25, f"early {th(c)} century", "quarter")
    if kind == "late":
        return (b + 76, b + 100, f"late {th(c)} century", "quarter")


def parse_pl(t):
    """'4. ćw. XIV w.' / 'XV w.' / 'przełom XV/XVI w.' / '1430' / '1430-1450' -> list of spans."""
    t = t.strip()
    out = []
    for m in re.finditer(r"\b(1[0-9]{3})(?:\s*[-–]\s*(1[0-9]{3}))?\b", t):
        a, b = int(m[1]), int(m[2] or m[1])
        out.append((a, max(a, b), f"{a}" + (f"–{b}" if b != a else ""), "year"))
    if out:
        return out
    m = re.search(r"przełom\s+([IVX]+)\s*/\s*([IVX]+)", t)
    if m and m[1] in ROMAN:
        c = ROMAN[m[1]]
        return [(c * 100 - 10, c * 100 + 10, f"turn of the {th(c)} and {th(c + 1)} centuries", "turn")]
    for m in re.finditer(r"(?:(\d)\.\s*(ćw|poł|tercja)\.?\s*|(poł|pocz|koniec|kon)\.?\s*)?([IVX]+)\s*w\b", t):
        if m[4] not in ROMAN:
            continue
        c = ROMAN[m[4]]
        if m[2]:
            part = ({"ćw": "quarter", "poł": "half", "tercja": "third"}[m[2]], int(m[1]))
        elif m[3]:
            part = {"poł": ("mid", 0), "pocz": ("early", 0), "koniec": ("late", 0), "kon": ("late", 0)}[m[3]]
        else:
            part = None
        try:
            out.append(century_span(c, part))
        except (IndexError, TypeError):
            out.append(century_span(c))
    if not out:
        m = re.findall(r"\b([IVX]+)\s*[-–]\s*([IVX]+)\b", t)
        for a, b in m:
            if a in ROMAN and b in ROMAN:
                out.append((century_span(ROMAN[a])[0], century_span(ROMAN[b])[1], f"{th(ROMAN[a])}–{th(ROMAN[b])} century", "century"))
    return out


VL_DATING = re.compile(r"^(?:(eerste|tweede|derde|vierde|laatste) (kwart|helft) )?(?:(begin|midden|einde) )?(\d+)de eeuw$")


def parse_vl(label):
    m = VL_DATING.match(label.strip())
    if not m:
        return None
    c = int(m[4])
    if m[1]:
        k = {"eerste": 1, "tweede": 2, "derde": 3, "vierde": 4, "laatste": 4 if m[2] == "kwart" else 2}[m[1]]
        return century_span(c, ("quarter" if m[2] == "kwart" else "half", k))
    if m[3]:
        return century_span(c, {"begin": ("early", 0), "midden": ("mid", 0), "einde": ("late", 0)}[m[3]])
    return century_span(c)


VL_TYPES = [("kathedr", "cathedral"), ("basiliek", "basilica"), ("abdijkerk", "abbey church"), ("abdij", "abbey"),
            ("kloosterkerk", "abbey church"), ("prior", "priory"), ("kartuiz", "charterhouse"), ("begijnhofkerk", "church"),
            ("klooster", "convent"), ("commanderij", "commandery"), ("kruisgang", "cloister"), ("synago", "synagogue"),
            ("kapel", "chapel"), ("kerk", "church")]
VL_SKIP = ("kerkhof", "kerkhoven", "kerkwegel", "kerkomgeving", "kapelanij", "kapelaan")
PL_TYPES = {"kościół": "church", "cerkiew": "church", "klasztor": "monastery", "budynek klasztorny": "monastery",
            "kaplica": "chapel", "synagoga": "synagogue", "krużganek": "cloister"}


def vl_type(o):
    for t in (x["label"].lower() for x in o["terms"] if x["k"] == "typologie"):
        if any(s in t for s in VL_SKIP):
            continue
        for w, typ in VL_TYPES:
            if w in t:
                return typ
    return None


def pl_type(r):
    typ = PL_TYPES.get(r["FUNKCJA"].strip())
    n = r["NAZWA"].lower()
    if typ == "church":
        for w, t in (("katedr", "cathedral"), ("bazylik", "basilica"), ("kolegiat", "collegiate church"), ("klasztor", "abbey church")):
            if w in n:
                return t
    return typ


def pl_rows():
    with open(REG / "pl_nid.csv", encoding="cp1250", newline="") as fh:
        for r in csv.DictReader(fh, delimiter=";"):
            if r["STYL_ARCHITEKTONICZNY"].strip() == "gotycki" and pl_type(r):
                yield r


def place_key(r):
    return "|".join(r[k].strip() for k in ("MIEJSCOWOSC", "GMINA", "POWIAT", "WOJEWODZTWO"))


def campaigns_from(spans, era, role="register"):
    camps = [{"from": a, "to": b, "label": l, "precision": p, "role": role, "fr": None} for a, b, l, p in sorted(set(spans))]
    gothic = [c for c in camps if era[0] <= c["from"] and c["to"] <= era[1]]
    return camps, gothic


def blank(id_, country, country_q):
    return {"id": id_, "country": country, "country_q": country_q, "denomination": [], "denomination_en": [], "insee": "", "dept": "",
            "address": "", "level": "era", "styles": [], "campaigns": [], "first": None, "first_label": None, "dated_years": [],
            "historique": "", "description": "", "authors": [], "protection": [], "designations": [], "protection_note": "",
            "world_heritage": False, "ownership": "", "ownership_en": "", "decor": [], "merimee_updated": None, "inventaire": [],
            "wikidata": None, "objects": None, "photos": None, "name_en": None, "commons": None, "image_file": None, "enwiki": None,
            "frwiki": None, "wd_inception": None, "protected_since": None, "ext": {}}


PL_VOIV = {"dolnośląskie": "Lower Silesian", "kujawsko-pomorskie": "Kuyavian-Pomeranian", "lubelskie": "Lublin", "lubuskie": "Lubusz",
           "łódzkie": "Łódź", "małopolskie": "Lesser Poland", "mazowieckie": "Masovian", "opolskie": "Opole", "podkarpackie": "Podkarpackie",
           "podlaskie": "Podlaskie", "pomorskie": "Pomeranian", "śląskie": "Silesian", "świętokrzyskie": "Świętokrzyskie",
           "warmińsko-mazurskie": "Warmian-Masurian", "wielkopolskie": "Greater Poland", "zachodniopomorskie": "West Pomeranian"}
REGION_ALIAS = {"Zachodniopomorskie Voivodeship": "West Pomeranian Voivodeship", "Flemish Region": "Flanders"}


def apply(B, era):
    """Join the registers into B (France + Wikidata buildings, keyed by id). Returns a count per register."""
    stats = collections.Counter()
    if not (REG / "fetched.json").exists():
        return stats
    wdids = json.load(open(REG / "wd_reg_ids.json", encoding="utf-8"))
    by_ext = collections.defaultdict(dict)
    for b in B.values():
        for p in WD_PROPS:
            for v in (b.get("ext") or {}).get(p, []):
                by_ext[p][v] = b

    def link(b, w):
        """Fill Wikidata fields on a register-only record from the id lookup."""
        if not w:
            return
        b["wikidata"] = w["q"]; b["name_en"] = w.get("label_en"); b["image_file"] = w.get("image"); b["enwiki"] = w.get("enwiki")

    # Flanders -------------------------------------------------------------------------------------------
    for o in json.load(open(REG / "vl_objects.json", encoding="utf-8")).values():
        typ = vl_type(o)
        if not typ or o.get("status") == "gesloopt":
            stats["vl skipped (not a religious building, or demolished)"] += 1; continue
        spans = [s for s in (parse_vl(t["label"]) for t in o["terms"] if t["k"] == "datering") if s]
        camps, gothic = campaigns_from(spans, era)
        styles = sorted({t["label"] for t in o["terms"] if t["k"] == "stijl"})
        prot = [d for d in o["designations"] if d["protected"] and not d["to"]]
        since = [int(d["from"][-4:]) for d in prot if d["from"]]
        reg = {"name": "Inventaris Onroerend Erfgoed", "short": "Inventaris", "id": str(o["id"]), "url": o["uri"],
               "licence": "Modellicentie Gratis Hergebruik v1.0", "title": o["name"], "summary": o["summary"], "lang": "nl",
               "styles": styles, "types": [t["label"] for t in o["terms"] if t["k"] == "typologie"],
               "dating": [t["label"] for t in o["terms"] if t["k"] == "datering"],
               "designations": [{"label": d["type"], "since": d["from"]} for d in o["designations"] if not d["to"]]}
        b = by_ext["P1764"].get(str(o["id"]))
        if b is None:
            if not gothic:
                stats["vl skipped (no dating in the Gothic era)"] += 1; continue
            b = blank(f"VL{o['id']}", "Belgium", "Q31")
            b["level"] = "confirmed"
            b.update(name=o["name"], type=typ, commune=o.get("deelgemeente") or o.get("gemeente") or "", dept_name=o.get("provincie") or "",
                     region="Flanders", address=o.get("address") or "", lat=o["lat"], lon=o["lon"], denomination=reg["types"],
                     denomination_en=[typ])
            link(b, wdids["P1764"].get(str(o["id"])))
            B[b["id"]] = b; stats["vl added"] += 1
        else:
            stats["vl joined to Wikidata"] += 1
        b["register"] = reg
        b["styles"] = b["styles"] or ["Gothic (gotiek, in the register)"]
        if camps:
            b["campaigns"], b["reg_dated"] = camps, True
            b["first"] = min((c["from"] for c in gothic), default=None)
            b["first_label"] = min(gothic, key=lambda c: c["from"])["label"] if gothic else None
        if since:
            b["protected_since"] = min([y for y in [b.get("protected_since")] if y] + since)
        b["region"] = "Flanders" if b["region"] in ("Belgium", "Flemish Region", "") else b["region"]

    # Poland ---------------------------------------------------------------------------------------------
    places = json.load(open(REG / "pl_places.json", encoding="utf-8")) if (REG / "pl_places.json").exists() else {}
    for r in pl_rows():
        iid = r["INSPIRE_ID"].strip()
        spans = parse_pl(r["CHRONOLOGIA"])
        camps, gothic = campaigns_from(spans, era)
        reg = {"name": "Rejestr zabytków nieruchomych, Narodowy Instytut Dziedzictwa", "short": "NID register", "id": iid,
               "url": r["LINK"].strip(), "licence": "CC BY 4.0", "title": r["NAZWA"].strip(), "lang": "pl",
               "styles": [r["STYL_ARCHITEKTONICZNY"].strip()], "types": [r["FUNKCJA"].strip()], "dating": [r["CHRONOLOGIA"].strip()],
               "material": r["MATERIAL_BUDOWY"].strip(), "documents": r["WYKAZ_DOKUMENTOW"].strip(),
               "designations": [{"label": "rejestr zabytków (register of monuments)", "since": r["DATA_WPISU"].strip()}]}
        b = by_ext["P4115"].get(iid)
        if b is None:
            w = wdids["P4115"].get(iid)
            b = blank(f"PL{re.sub(r'[^0-9A-Za-z]+', '', iid.split('NID_N_')[-1])}", "Poland", "Q36")
            b["level"] = "confirmed"  # the register itself records the Gothic style
            town = r["MIEJSCOWOSC"].strip()
            b.update(name=r["NAZWA"].strip()[:1].upper() + r["NAZWA"].strip()[1:], type=pl_type(r), commune=town,
                     dept_name=r["POWIAT"].strip(), region=PL_VOIV.get(r["WOJEWODZTWO"].strip(), r["WOJEWODZTWO"].strip()) + " Voivodeship",
                     address=" ".join(x for x in (r["ULICA"].strip(), r["NR_ADRESOWY"].strip()) if x),
                     denomination=[r["FUNKCJA"].strip()], denomination_en=[pl_type(r)], lat=None, lon=None)
            link(b, w)
            if w and w.get("lat"):
                b["lat"], b["lon"] = w["lat"], w["lon"]
            elif places.get(place_key(r)):
                b["lat"], b["lon"] = places[place_key(r)]; b["approx_position"] = "town"
            B[b["id"]] = b; stats["pl added"] += 1
        else:
            stats["pl joined to Wikidata"] += 1
        b["register"] = reg
        b["styles"] = b["styles"] or ["Gothic (gotycki, in the register)"]
        if camps:
            b["campaigns"], b["reg_dated"] = camps, True
            b["first"] = min((c["from"] for c in gothic), default=None)
            b["first_label"] = min(gothic, key=lambda c: c["from"])["label"] if gothic else None
        y = r["DATA_WPISU"][:4]
        if y.isdigit():
            b["protected_since"] = min([v for v in [b.get("protected_since")] if v] + [int(y)])

    # England --------------------------------------------------------------------------------------------
    nhle = json.load(open(REG / "nhle.json", encoding="utf-8")) if (REG / "nhle.json").exists() else {}
    for e, b in by_ext["P1216"].items():
        n = nhle.get(e)
        if not n:
            continue
        b["register"] = {"name": "National Heritage List for England, Historic England", "short": "NHLE", "id": e,
                         "url": f"https://historicengland.org.uk/listing/the-list/list-entry/{e}", "licence": "Open Government Licence v3.0",
                         "title": n["name"], "lang": "en", "grade": n["grade"],
                         "designations": [{"label": f"Listed building, Grade {n['grade']}", "since": n["date"]}]}
        if n["date"]:
            b["protected_since"] = min([v for v in [b.get("protected_since")] if v] + [int(n["date"][:4])])
        stats["nhle joined"] += 1
    for b in B.values():
        b["region"] = REGION_ALIAS.get(b["region"], b["region"])
    return stats


if __name__ == "__main__":
    cmd = (sys.argv[1:] or ["fetch"])[0]
    fetch(refresh=cmd == "refresh")
