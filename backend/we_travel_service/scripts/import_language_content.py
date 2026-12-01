"""
Original per-language texts for every city and tour page (client feedback 23/11 §3.1, §3.2).

Each language version of the Tours website must show the text of its OWN
legacy domain — never a machine translation of the English text:

    English    → www.artchitectours.com
    Spanish    → www.artchitectours.es
    French     → www.artchitectours.fr
    Catalan    → www.artchitectours.cat
    Portuguese → artchitectours.com.br

The legacy sites are separate WordPress installs (no hreflang links between
them), so this script matches the pages itself:

  * Tours: the new tour slug ends in the .com WordPress post id
    (`barcelona---modernism-and-gaudí-10477`), which gives the exact English
    source. In the other domains it looks at the tours of the same city
    (portfolio category, with localized city names: Sevilla / Séville /
    Sevilha…) and scores candidates by the overlap of word stems in the title,
    a shared featured image and the publication date. Each candidate is used
    at most once; matches below --min-score are only reported.
  * Cities: the city overview pages ("Tours in Barcelona", "Tours en
    Barcelona", "Visiter Barcelone", "Tours a Barcelona", "Tours em
    Barcelona"), matched by localized city name.

Output
  * tours   → we_travel.trips.trip_metadata.translations[<lang>] =
              {title, city, description, source: "wp:<domain>", source_url}
              (the website shows a stored translation before anything else).
              An entry with source "manual" (written by staff in the Admin
              translation modal) is never replaced.
  * cities  → Tours CMS page `destination-<slug>`, section `intro`
              (body = original text, per language), written through the
              Tours CMS API with translate=false so no machine translation is
              generated for the other languages.
  * CSV report of every match (score, source URL) and every page without a
    source in some language.

SAFE BY DEFAULT — dry run unless --apply. --apply backs up every trip row it
changes before committing.

Usage
  # dry run with live WordPress + database
  python -m backend.we_travel_service.scripts.import_language_content
  # offline dry run (JSON dumps of the public APIs)
  python -m backend.we_travel_service.scripts.import_language_content \\
      --wp-cache wp/all.json --trips-json trips.json --destinations-json dest.json
  # apply
  python -m backend.we_travel_service.scripts.import_language_content --apply \\
      --cms-api https://3-111-170-250.sslip.io/tours/api
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

HERE = Path(__file__).resolve().parent

DOMAINS = {
    # lang code used in trip_metadata.translations / CMS language code / WP host
    "en": ("ENG", "https://www.artchitectours.com"),
    "es": ("ESP", "https://www.artchitectours.es"),
    "fr": ("FRA", "https://www.artchitectours.fr"),
    "ca": ("CAT", "https://www.artchitectours.cat"),
    "pt": ("PORT", "https://artchitectours.com.br"),
}
WP_CACHE_KEYS = {"en": "com", "es": "es", "fr": "fr", "ca": "cat", "pt": "com.br"}

# Localized city names → canonical (English) name. Accent/case-insensitive.
CITY_ALIASES = {
    "Seville": ["sevilla", "seville", "sevilha", "sevilla"],
    "London": ["londres", "londra"],
    "Lisbon": ["lisboa", "lisbonne"],
    "Copenhagen": ["copenhague", "copenhaguen", "copenhaga"],
    "Munich": ["munich", "munchen", "munic", "munique"],
    "Venice": ["venecia", "venise", "veneza", "venezia"],
    "Rome": ["roma"],
    "Milan": ["milan", "milano", "milao"],
    "Prague": ["praga"],
    "Vienna": ["viena", "vienne"],
    "Athens": ["atenas", "athenes", "atenes"],
    "Brussels": ["bruselas", "bruxelles", "brussel·les", "brusselles", "bruxelas"],
    "New York": ["nueva york", "nova york", "nova iorque"],
    "Mexico City": ["ciudad de mexico", "mexico", "cdmx", "ciutat de mexic", "cidade do mexico", "mexico df", "mexic df", "ciudad de mexico df"],
    "Moscow": ["moscu", "moscou"],
    "Saint Petersburg": ["san petersburgo", "saint petersbourg", "sant petersburg", "sao petersburgo", "st petersburg"],
    "Tokyo": ["tokio", "toquio"],
    "Beijing": ["pekin", "pequim"],
    "Edinburgh": ["edimburgo", "edimbourg"],
    "Cordoba": ["cordoba", "cordoue", "cordova"],
    "Seoul": ["seul", "seoul"],
    "Stockholm": ["estocolmo"],
    "Krakow": ["cracovia", "cracovie", "cracovia"],
    "Basel": ["basilea", "bale", "basileia"],
    "Zurich": ["zurich"],
    "Turin": ["turin", "torino", "turim", "tori"],
    "Florence": ["florencia", "florence", "florenca", "florencia"],
    "Hamburg": ["hamburgo", "hambourg"],
    "Marseille": ["marsella", "marselha", "marsella"],
    "Bordeaux": ["burdeos"],
    "Istanbul": ["estambul", "istambul"],
    "Tbilisi": ["tiflis"],
    "Cape Town": ["ciudad del cabo", "le cap", "cidade do cabo", "ciutat del cap"],
    "Havana": ["la habana", "la havane", "havana", "l havana"],
    "Singapore": ["singapur", "singapour", "singapura"],
    "Sao Paulo": ["sao paulo"],
    "Brasilia": ["brasilia"],
    "Tehran": ["teheran", "teera"],
    "Ljubljana": ["liubliana"],
    "Vilnius": ["vilna"],
    "Warsaw": ["varsovia", "varsovie"],
    "Malaga": ["malaga"],
    "Geneva": ["ginebra", "geneve", "genebra"],
    "Antwerp": ["amberes", "anvers", "antuerpia"],
    "Rotterdam": ["roterdam", "roterdao"],
    "The Hague": ["la haya", "la haye", "haia"],
    "Bilbao": ["bilbo"],
    "Santiago de Chile": ["santiago de chile", "santiago"],
    "Santiago de Compostela": ["santiago de compostela", "compostela"],
    "Rio de Janeiro": ["rio de janeiro", "rio"],
    "Buenos Aires": ["buenos aires"],
    "Montevideo": ["montevideu"],
    "Cartagena de Indias": ["cartagena de indias", "cartagena"],
    "Panama City": ["ciudad de panama", "panama"],
    "Saint-Denis": ["saint denis"],
    "Dubai": ["dubai", "dubay"],
    "Abu Dhabi": ["abu dabi"],
    "Doha": ["doha"],
    "Kyoto": ["kioto", "quioto"],
    "Shanghai": ["shanghai", "xangai"],
    "Hong Kong": ["hong kong"],
    "New Delhi": ["nueva delhi", "new delhi", "nova delhi", "nouvelle delhi", "delhi"],
    "Belo Horizonte": ["belo horizonte"],
    "Ouro Preto": ["ouro preto"],
    "Porto": ["oporto", "porto"],
    "Valencia": ["valencia", "valence"],
    "Strasbourg": ["estrasburgo"],
    "Lyon": ["lyon", "lion"],
    "Nantes": ["nantes"],
    "Glasgow": ["glasgow"],
    "Dusseldorf": ["dusseldorf"],
    "Frankfurt": ["frankfurt", "francfort", "frankfurt am main", "francoforte"],
    "Cologne": ["colonia", "cologne", "kolonia"],
}

# Additional local names found on .fr / .cat / .com.br — merged, never replacing the list above.
_EXTRA_ALIASES = {
    "Barcelona": ["barcelone"],
    "Madrid": ["madri"],
    "Berlin": ["berlim"],
    "Zurich": ["zurique", "zuric"],
    "Helsinki": ["helsinque"],
    "Bahrain": ["bahrein", "barhein"],
    "Bucharest": ["bucarest", "bucareste"],
    "Beirut": ["beyrouth"],
    "Jakarta": ["yakarta", "jacarta"],
    "Hungary": ["hungria", "hongrie"],
    "Cartagena de Indias": ["carthagene des indes", "cartagena d indies", "la cartagena das indias", "cartagena das indias"],
    "Panama City": ["la ville de panama", "ciutat de panama", "cidade do panama"],
    "Santiago de Compostela": ["saint jacques de compostelle", "santiago de compostel la"],
    "Santiago de Chile": ["santiago du chili", "santiago de xile", "santiago do chile"],
    "Bordeaux": ["burdeus"],
    "Edinburgh": ["edimburg"],
    "Stockholm": ["estocolm"],
    "Lyon": ["lio"],
    "Milan": ["mila"],
    "Tbilisi": ["tbilissi"],
}
for _city, _aliases in _EXTRA_ALIASES.items():
    CITY_ALIASES.setdefault(_city, [])
    CITY_ALIASES[_city] = CITY_ALIASES[_city] + [a for a in _aliases if a not in CITY_ALIASES[_city]]

CITY_PAGE_CATEGORIES = {"cities", "ciudades", "ciutats", "villes", "cidades"}
GENERIC_CATEGORIES = CITY_PAGE_CATEGORIES | {
    "destacada", "featured", "remarquable", "architecture tours", "tours de arquitectura",
    "visites d architecture", "tours de arquitetura", "europa", "europe", "espana", "asia",
    "america", "africa", "oceania", "middle east", "oriente medio",
}
CITY_PAGE_TITLE_RE = re.compile(
    r"^(tours? (in|en|a|em|à|na|no)|visiter|visitar|visita[r]? |architecture tours? in|tours de arquitectura en)\b",
    re.I,
)
STOP = set(
    """the and of in de del la el los las y e et le les des du a da do das dos em en
    tour tours visit visite visita arquitectura architecture arquitetura city ciudad ville
    cidade ciutat from to desde au aux com con amb with avec between entre por pour per for
    su sus its son seu sua""".split()
)


def norm(value: Optional[str]) -> str:
    s = unicodedata.normalize("NFD", html.unescape(value or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


ALIAS_TO_CITY: Dict[str, str] = {}
for canonical, aliases in CITY_ALIASES.items():
    ALIAS_TO_CITY[norm(canonical)] = canonical
    for a in aliases:
        ALIAS_TO_CITY.setdefault(norm(a), canonical)


def canonical_city(name: str) -> str:
    n = norm(name)
    return ALIAS_TO_CITY.get(n, n.title())


def stems(text: str) -> set:
    return {w[:5] for w in norm(text).split() if w not in STOP and len(w) > 2}


def wp_title(item) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", item["title"]["rendered"])).strip()


def wp_categories(item) -> List[str]:
    return [
        t["name"]
        for group in item.get("_embedded", {}).get("wp:term", []) or []
        for t in group
        if t.get("taxonomy") == "portfolio_category"
    ]


def wp_image_key(item) -> str:
    media = (item.get("_embedded", {}).get("wp:featuredmedia") or [{}])[0] or {}
    url = media.get("source_url") or ""
    return re.sub(r"(-\d+x\d+)?(-scaled)?\.\w+$", "", url.rsplit("/", 1)[-1].lower())


TITLE_PREFIX_RE = re.compile(
    r"^(?:tours? de arquitectura en|architecture tours? in|tours? d.architecture (?:à|a)|"
    r"tours?\s+(?:in|en|a|em|à|na|no)|visiter|visitar|visita)\s+",
    re.I,
)
DASH_RE = re.compile(r"\s+[–-]\s+|\s*:\s+")


def is_city_page(item) -> bool:
    """City overview page: "Tours in Barcelona" / "Visiter Barcelone" — no " – subtitle"."""
    title = wp_title(item)
    if DASH_RE.search(title):
        return False
    cats = {norm(c) for c in wp_categories(item)}
    return bool(TITLE_PREFIX_RE.match(title)) or bool(cats & CITY_PAGE_CATEGORIES)


def item_city(item) -> Optional[str]:
    title = wp_title(item)
    rest = TITLE_PREFIX_RE.sub("", title, count=1).strip()
    if DASH_RE.search(rest):
        return canonical_city(DASH_RE.split(rest, 1)[0])
    if is_city_page(item) and rest and rest != title or TITLE_PREFIX_RE.match(title):
        return canonical_city(rest)
    cats = [c for c in wp_categories(item) if norm(c) not in GENERIC_CATEGORIES]
    return canonical_city(cats[0]) if cats else None


def subtitle(title: str) -> str:
    parts = re.split(r"\s+[–-]\s+", title, maxsplit=1)
    return parts[1] if len(parts) > 1 else title


BLOCK_RE = re.compile(r"<(p|h[1-6]|li)\b[^>]*>(.*?)</\1>", re.I | re.S)
SHORTCODE_RE = re.compile(r"\[/?[a-z_]+[^\]]*\]", re.I)
INFO_LINE_RE = re.compile(
    r"^(languages available|idiomas disponibles|langues disponibles|idiomes disponibles|idiomas disponíveis|"
    r"customizable tour|tour personalizable|visite personnalisable|tour personalitzable|tour personalizável|"
    r"recommended group|grupo recomendado|groupe recommandé|grup recomanat|"
    r"duration|duración|durée|durada|duração|book now|reservar|réserver)\b",
    re.I,
)


def html_to_paragraphs(rendered: str) -> List[str]:
    text = SHORTCODE_RE.sub(" ", rendered or "")
    out: List[str] = []
    for tag, inner in BLOCK_RE.findall(text):
        plain = html.unescape(re.sub(r"<[^>]+>", " ", inner))
        plain = re.sub(r"\s+", " ", plain).strip()
        if not plain or INFO_LINE_RE.match(plain):
            continue
        if tag.lower() == "li":
            plain = f"· {plain}"
        if out and out[-1] == plain:
            continue
        out.append(plain)
    return out


TRAILING_WIDGET_RE = re.compile(
    r"clients? (and|&) collaborators|clientes y colaboradores|clients et collaborateurs|"
    r"clients i col·laboradors|clientes e colaboradores|latest (posts|news)|últimas noticias|"
    r"dernières actualités|últimes notícies|últimas notícias|related posts|entradas relacionadas",
    re.I,
)


def html_to_clean_html(rendered: str, city: Optional[str] = None) -> str:
    """Original page text as simple, clean HTML for the city CMS page (§3.1/§3.2):
    headings → <h3>, paragraphs → <p>, list items → <ul><li>; tour-card titles
    ("Barcelona – Eixample – Modernism", the old portfolio grid) and booking/info
    lines are dropped — the new page lists the tours itself."""
    text = SHORTCODE_RE.sub(" ", rendered or "")
    city_norms = {norm(a) for a in ([city] + CITY_ALIASES.get(city or "", []))} if city else set()
    out: List[str] = []
    in_list = False
    seen = set()
    for tag, inner in BLOCK_RE.findall(text):
        plain = html.unescape(re.sub(r"<[^>]+>", " ", inner))
        plain = re.sub(r"\s+", " ", plain).strip()
        if not plain or INFO_LINE_RE.match(plain) or plain in seen:
            continue
        # The old pages end with widgets (client logos, latest posts): stop there.
        if tag.lower().startswith("h") and TRAILING_WIDGET_RE.search(plain):
            break
        # The news carousel repeats each title twice in one item ("TITLE TITLE"):
        # it is the start of the trailing widgets.
        words = plain.split()
        half = len(words) // 2
        if tag.lower() == "li" and half >= 2 and len(words) % 2 == 0 and words[:half] == words[half:]:
            break
        # Blog-post teasers ("… [...]") and their meta lines ("12 May 2024 | News |").
        if re.search(r"\[(\.\.\.|…)\]\s*$", plain) or (len(plain) < 120 and plain.rstrip().endswith("|")):
            continue
        head = DASH_RE.split(TITLE_PREFIX_RE.sub("", plain, count=1), 1)
        if len(head) > 1 and norm(head[0]) in city_norms and len(plain) < 160:
            continue  # tour card title
        seen.add(plain)
        esc = html.escape(plain, quote=False)
        t = tag.lower()
        if t == "li":
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{esc}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        out.append(f"<h3>{esc}</h3>" if t.startswith("h") else f"<p>{esc}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


# ---------------------------------------------------------------------------
def load_wp(args) -> Dict[str, list]:
    if args.wp_cache:
        data = json.loads(Path(args.wp_cache).read_text("utf-8"))
        return {lang: data.get(key, []) for lang, key in WP_CACHE_KEYS.items()}
    out: Dict[str, list] = {}
    for lang, (_code, base) in DOMAINS.items():
        items, page = [], 1
        while True:
            res = requests.get(
                f"{base}/wp-json/wp/v2/avada_portfolio",
                params={"per_page": 100, "page": page, "_embed": "wp:featuredmedia,wp:term"},
                timeout=180,
            )
            if res.status_code != 200:
                break
            batch = res.json()
            if not batch:
                break
            items += batch
            if page >= int(res.headers.get("X-WP-TotalPages", "1")):
                break
            page += 1
        out[lang] = items
        print(f"  {base}: {len(items)} portfolio items")
    return out


def score(en_item, cand) -> float:
    a, b = stems(subtitle(wp_title(en_item))), stems(subtitle(wp_title(cand)))
    s = (len(a & b) / len(a | b)) if (a or b) else 0.0
    if wp_image_key(en_item) and wp_image_key(en_item) == wp_image_key(cand):
        s += 0.6
    try:
        d1 = datetime.fromisoformat(en_item["date"][:19])
        d2 = datetime.fromisoformat(cand["date"][:19])
        days = abs((d1 - d2).days)
        s += 0.3 if days <= 3 else 0.2 if days <= 45 else 0.0
    except (KeyError, ValueError):
        pass
    return s


def match_tours(tours: List[dict], wp: Dict[str, list], min_score: float):
    en_by_id = {item["id"]: item for item in wp["en"]}
    results = []  # (tour, lang, cand|None, score, en_item)
    for lang in ("es", "fr", "ca", "pt"):
        pool: Dict[str, list] = {}
        for item in wp[lang]:
            if is_city_page(item):
                continue
            city = item_city(item)
            if city:
                pool.setdefault(norm(city), []).append(item)
        pairs = []
        for tour in tours:
            m = re.search(r"-(\d{3,6})$", tour["slug"] or "")
            en_item = en_by_id.get(int(m.group(1))) if m else None
            if not en_item:
                results.append((tour, lang, None, 0.0, None))
                continue
            city = norm(item_city(en_item) or tour.get("destination") or "")
            for cand in pool.get(city, []):
                pairs.append((score(en_item, cand), tour, cand, en_item))
            tour.setdefault("_en_item", en_item)
        pairs.sort(key=lambda p: -p[0])
        used_tours, used_cands = set(), set()
        for sc, tour, cand, en_item in pairs:
            if sc < min_score or tour["id"] in used_tours or cand["id"] in used_cands:
                continue
            used_tours.add(tour["id"])
            used_cands.add(cand["id"])
            results.append((tour, lang, cand, sc, en_item))
        for tour in tours:
            if tour["id"] not in used_tours and tour.get("_en_item"):
                results.append((tour, lang, None, 0.0, tour["_en_item"]))
    return results


def match_cities(destinations: List[dict], wp: Dict[str, list]):
    pages: Dict[str, Dict[str, dict]] = {}
    for lang, items in wp.items():
        for item in items:
            if is_city_page(item):
                city = item_city(item)
                if city:
                    pages.setdefault(lang, {}).setdefault(norm(city), item)
    out = []
    for dest in destinations:
        key = norm(canonical_city(dest["name"]))
        for lang in DOMAINS:
            out.append((dest, lang, pages.get(lang, {}).get(key)))
    return out


def _slugify(value: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", norm(value))).strip("-")


def public_slug(dest: dict, all_tours_dests: List[dict]) -> str:
    """Mirror of the website's clean slug (architectural-canvas src/lib/destinations/slug.ts)."""
    base = _slugify(dest["name"])
    if not base:
        return dest["slug"]
    same_name = sum(1 for d in all_tours_dests if _slugify(d["name"]) == base)
    taken = any(d["slug"] == base and d is not dest for d in all_tours_dests)
    return base if same_name == 1 and (base == dest["slug"] or not taken) else dest["slug"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--min-score", type=float, default=0.25)
    ap.add_argument("--wp-cache", help="JSON {com|es|fr|cat|com.br: [portfolio items]} instead of live WordPress")
    ap.add_argument("--trips-json", help="offline: dump of GET /we-travel/api/v1/trips")
    ap.add_argument("--destinations-json", help="offline: dump of GET /we-travel/api/v1/public/destinations")
    ap.add_argument("--cms-api", default="https://3-111-170-250.sslip.io/tours/api", help="Tours CMS API base (cities)")
    ap.add_argument("--report", default=str(HERE / "import-language-content-report.csv"))
    ap.add_argument("--cities-only", action="store_true",
                    help="write only the city texts (Tours CMS API); no database needed")
    args = ap.parse_args(argv)

    print("Loading WordPress portfolio items…")
    wp = load_wp(args)

    db = None
    if args.trips_json:
        raw = json.loads(Path(args.trips_json).read_text("utf-8"))
        trips = raw if isinstance(raw, list) else raw.get("data", [])
        dests_raw = json.loads(Path(args.destinations_json).read_text("utf-8")) if args.destinations_json else {"data": []}
        dests = dests_raw if isinstance(dests_raw, list) else dests_raw.get("data", [])
    else:
        sys.path.insert(0, str(HERE.parents[2]))
        from backend.we_travel_service.app.db_config import SessionLocal  # noqa: E402
        from backend.we_travel_service.app import models  # noqa: E402

        db = SessionLocal()
        trips = [
            {"id": t.id, "slug": t.slug, "title": t.title, "destination": t.destination, "trip_metadata": t.trip_metadata, "_row": t}
            for t in db.query(models.Trip).all()
        ]
        dests = [
            {"slug": d.slug, "name": d.name, "country": d.country, "destination_type": d.destination_type}
            for d in db.query(models.Destination).all()
        ]

    def meta_of(t):
        m = t.get("trip_metadata")
        try:
            return json.loads(m) if isinstance(m, str) else (m or {})
        except ValueError:
            return {}

    tours = [t for t in trips if meta_of(t).get("tripType") == "tour"]
    tour_dests = [d for d in dests if (d.get("destination_type") or "tours") in ("tours", "both")]
    print(f"{len(tours)} tours, {len(tour_dests)} Tours destinations")

    report: List[dict] = []
    tour_matches = match_tours(tours, wp, args.min_score)
    updates: Dict[str, dict] = {}
    for tour, lang, cand, sc, en_item in tour_matches:
        report.append({
            "kind": "tour", "page": tour["slug"], "lang": lang,
            "status": "matched" if cand else ("no English source" if not en_item else "no source page in this language"),
            "score": f"{sc:.2f}" if cand else "",
            "english_source": en_item["link"] if en_item else "",
            "source": cand["link"] if cand else "",
            "source_title": wp_title(cand) if cand else "",
        })
        # Text typed / reviewed by staff in the Admin translation modal
        # (source "manual") is never replaced (audit 30/11 B5).
        current = (meta_of(tour).get("translations") or {}).get(lang)
        if cand and isinstance(current, dict) and current.get("source") == "manual":
            report[-1]["status"] = "kept: staff-written text (source manual)"
            continue
        if cand:
            title = wp_title(cand)
            paragraphs = html_to_paragraphs(cand["content"]["rendered"])
            updates.setdefault(tour["id"], {})[lang] = {
                "title": TITLE_PREFIX_RE.sub("", title, count=1).strip(),
                "city": DASH_RE.split(TITLE_PREFIX_RE.sub("", title, count=1).strip(), 1)[0].strip(),
                "description": "\n\n".join(paragraphs),
                "source": f"wp:{DOMAINS[lang][1].split('//')[1]}",
                "source_url": cand["link"],
                "imported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }

    city_matches = match_cities(tour_dests, wp)
    city_writes: List[Tuple[str, str, str, str]] = []
    for dest, lang, page in city_matches:
        slug = public_slug(dest, tour_dests)
        report.append({
            "kind": "city", "page": f"destination-{slug}", "lang": lang,
            "status": "matched" if page else "no source page in this language",
            "score": "", "english_source": "", "source": page["link"] if page else "",
            "source_title": wp_title(page) if page else "",
        })
        # City/language pairs that now come from the client's editorial documents
        # (city_hubs/content/<slug>.<lang>.json, follow-up 24/11) are never overwritten.
        if page and (HERE / "city_hubs" / "content" / f"{slug}.{DOMAINS[lang][0].lower()}.json").exists():
            report[-1]["status"] = "kept: editorial document (city_hubs)"
            continue
        if page:
            body = html_to_clean_html(page["content"]["rendered"], canonical_city(dest["name"]))
            city_writes.append((slug, DOMAINS[lang][0], body, page["link"]))

    with open(args.report, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(report[0].keys()))
        w.writeheader()
        w.writerows(report)

    def count(kind, lang):
        rows = [r for r in report if r["kind"] == kind and r["lang"] == lang]
        return f"{sum(r['status'] == 'matched' for r in rows)}/{len(rows)}"

    for lang in DOMAINS:
        print(f"  {lang}: tours {count('tour', lang) if lang != 'en' else '(source)'}   cities {count('city', lang)}")
    print(f"Report: {args.report}")

    if not args.apply:
        print("Dry run — nothing written. Re-run with --apply.")
        return 0

    if args.cities_only:
        ok = 0
        for slug, cms_lang, body, link in city_writes:
            res = requests.put(
                f"{args.cms_api}/cms/pages/destination-{slug}/sections/intro",
                params={"lang": cms_lang, "translate": "false"},
                json={"body": body},
                timeout=60,
            )
            ok += res.status_code < 300
        print(f"Cities: {ok}/{len(city_writes)} CMS intro sections written (tours skipped: --cities-only)")
        return 0

    # Tours → trip_metadata.translations
    if db is None:
        print("--apply needs the database (omit --trips-json).")
        return 2
    backup = []
    for tour in tours:
        langs = updates.get(tour["id"])
        if not langs:
            continue
        row = tour["_row"]
        backup.append({"id": row.id, "trip_metadata": row.trip_metadata})
        meta = meta_of(tour)
        translations = dict(meta.get("translations") or {})
        for lang, payload in langs.items():
            translations[lang] = {**(translations.get(lang) or {}), **payload}
        meta["translations"] = translations
        row.trip_metadata = json.dumps(meta, ensure_ascii=False)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (HERE / "backups").mkdir(exist_ok=True)
    (HERE / "backups" / f"language-content-trips-{stamp}.json").write_text(json.dumps(backup, default=str), "utf-8")
    db.commit()
    print(f"Tours: {len(backup)} rows updated (backup backups/language-content-trips-{stamp}.json)")

    # Cities → Tours CMS (translate=false: never generate machine translations)
    ok = 0
    for slug, cms_lang, body, link in city_writes:
        res = requests.put(
            f"{args.cms_api}/cms/pages/destination-{slug}/sections/intro",
            params={"lang": cms_lang, "translate": "false"},
            json={"body": body},
            timeout=60,
        )
        ok += res.status_code < 300
    print(f"Cities: {ok}/{len(city_writes)} CMS intro sections written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
