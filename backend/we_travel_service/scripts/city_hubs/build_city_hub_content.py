"""
Builds the city-page content files (client feedback 23/11 point 9 / follow-up Part A)
from the editorial documents supplied by the client (Tours_en_*.md, Tours_in_*.md).

Page content is kept word for word (bold/italic markup, paragraphs, numbered
lists, links). Editor-only material is NOT published but stored in internal
fields of the city page:
  - "Propuesta de contenido…", the URL line, the keyword blocks  → seo.body (SEO notes)
  - section labels ("1. Título H1", "# 4.", "H1"…)              → dropped
  - bracketed editorial notes ("(Nota: …)", "(Editorial note: …)") → dropped (acted upon)
  - "(ejemplos a ir desarrollando…)" in the blog heading           → dropped
  - footnote markers [1] [9] and "Editorial sources"              → editor_notes.body
  - "SEO TITLE AND META DESCRIPTION"                               → seo.title / seo.subtitle
  - proposed future blog articles (Spanish docs)                  → blog_ideas.body

Usage:
  python build_city_hub_content.py <folder with the .md documents> [out_dir]
Writes one JSON file per city into ./content (default).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Document → city configuration. Hero fields come from the existing site
# (country label, tagline from each language domain), the H1 and every other
# section from the document.
CITIES = {
    "Tours_en_Barcelona.md": dict(city="Barcelona", lang="ESP", slug="barcelona", country="España", hero_title="Barcelona",
                                  tagline="Modelo de urbanismo y Smart City", keyword="tour barcelona"),
    "Tours_en_Sevilla.md": dict(city="Seville", lang="ESP", slug="seville", country="España", hero_title="Sevilla",
                                tagline="Arquitecturas de los sentidos", keyword="arquitectura sevilla"),
    "Tours_en_Madrid.md": dict(city="Madrid", lang="ESP", slug="madrid", country="España", hero_title="Madrid",
                               tagline="Capitalidad, arte y espacio público", keyword="arquitectura de madrid"),
    "Tours_en_Londres.md": dict(city="London", lang="ESP", slug="london", country="Reino Unido", hero_title="Londres",
                                tagline="Tradición y modernidad", keyword="londres arquitectura"),
    "Tours_en_Lisboa.md": dict(city="Lisbon", lang="ESP", slug="lisbon", country="Portugal", hero_title="Lisboa",
                               tagline="Los efectos de la Expo’98", keyword="Tours en Lisboa"),
    "Tours_en_Berlin.md": dict(city="Berlin", lang="ESP", slug="berlin", country="Alemania", hero_title="Berlín",
                               tagline="Cosmopolita y experimental", keyword="tour arquitectura berlin"),
    "Tours_in_Milan.md": dict(city="Milan", lang="ENG", slug="milan", country="Italy", hero_title="Milan",
                              tagline="The vanguard of Italian architecture", keyword="Milan architecture Tours"),
    "Tours_in_Helsinki.md": dict(city="Helsinki", lang="ENG", slug="helsinki", country="Finland", hero_title="Helsinki",
                                 tagline="Capital of the design", keyword="Helsinki architecture Tours"),
}

# Proposed meta title/description for the Spanish documents (they have none) —
# marked "proposed – client to approve" in the report. Milan/Helsinki use the
# documents' own SEO block.
PROPOSED_SEO = {
    "Barcelona": ("Tour Barcelona: arquitectura con arquitectos locales",
                  "Tour Barcelona con arquitectos locales: Modernismo, Gaudí, Plan Cerdà y arquitectura contemporánea. Tours privados y a medida. Pide tu propuesta."),
    "Seville": ("Arquitectura Sevilla: tours con arquitectos locales",
                "Arquitectura Sevilla con arquitectos locales: mudéjar, regionalismo, Expo 92 y Metropol Parasol. Tours privados y a medida. Pide tu propuesta."),
    "Madrid": ("Arquitectura de Madrid: tours con arquitectos locales",
               "La arquitectura de Madrid con arquitectos locales: Paseo del Arte, Castellana, brutalismo y Madrid Río. Tours privados y a medida. Pide propuesta."),
    "London": ("Londres arquitectura: tours con arquitectos locales",
               "Londres arquitectura con arquitectos locales: High-Tech en la City, brutalismo del Barbican y regeneración urbana. Tours privados a medida."),
    "Lisbon": ("Tours en Lisboa con arquitectos locales | Artchitectours",
               "Tours en Lisboa con arquitectos locales: Baixa Pombalina, manuelino, Siza y Souto de Moura. Recorridos privados y a medida. Pide tu propuesta."),
    "Berlin": ("Tour arquitectura Berlín con arquitectos locales",
               "Tour arquitectura Berlín con arquitectos locales: Isla de los Museos, Reichstag, Potsdamer Platz y Hansaviertel. Tours privados a medida."),
}

# Tours named in "Which tour is right for you?" → tour page. None = no matching
# tour in the catalogue (listed in the report).
TOUR_LINKS = {
    "Barcelona": [("Tour del Modernismo", "barcelona---modernism-and-gaudí-10477"),
                  ("Tour de Urbanismo y Barcelona Moderna", "barcelona---21st-century-urbanism-spaces-for-people-18209"),
                  ("Tour de Arquitectura Contemporánea", "barcelona---contemporary-architecture-and-sustainability-10504")],
    "Seville": [("Tour de Arquitectura Islámica y Mudéjar", "seville---islamic-renaissance-and-colonial-cultural-overlapping-10860"),
                ("Tour del Regionalismo", None),
                ("Tour de Arquitectura Contemporánea", "seville---contemporary-architecture-i-dialogues-with-the-past-10875")],
    "Madrid": [("Tour del Paseo del Arte", "madrid---center-and-museums-9713"),
               ("Tour del Eje Castellana", "madrid---skyscrapers-stadium-and-grand-avenue-9754"),
               ("Tour de Brutalismo y vivienda colectiva", "madrid---collective-housing-social-and-private-21375")],
    "London": [("Tour de la City y el High-Tech", "london---old-town-and-financial-district-9493"),
               ("Tour de Brutalismo y regeneración", "battersea---landscape-in-transformation-from-industry-to-the-contemporary-city-19029"),
               ("Tour del legado olímpico", None)],
    "Lisbon": [("Tour de Lisboa clásica", "lisbon---classic-lisbon-12328"),
               ("Tour de Arquitectura contemporánea", None),
               ("Tour por el Eje de Museos", "lisbon---axis-of-museums-12336")],
    "Berlin": [("Tour de Berlín histórico", "berlin---architecture-between-history-and-contemporaneity-19557"),
               ("Tour de la reunificación", "berlin---city-center-9540"),
               ("Tour del Berlín moderno", "berlin---west-berlin-14645")],
    "Milan": [("Porta Nuova", "milan---porta-nuova-urban-regeneration-and-vertical-landscape-19421"),
              ("CityLife", "milan---the-citylife-project-19414"),
              ("Design", "milan---design-tour-11243")],
    "Helsinki": [("Otaniemi", "helsinki---otaniemi-university-campus-in-espoo-15432"),
                 ("Tapiola", "helsinki---garden-city-in-tapiola-espoo-15463"),
                 ("Architecture and the City", "helsinki---architecture-and-the-city-exploring-helsinkis-architectural-icons-19429"),
                 ("Alvar Aalto and contemporary architecture", None)],
}

# Old WordPress article URL → new blog slug (new URL /blog/<slug>).
BLOG_SLUG_FROM_URL = re.compile(r"https?://(?:www\.)?artchitectours\.com/([^/?#]+)/?")

SECTION_KEYS = [
    ("h1", [r"t[ií]tulo h1", r"h1$"]),
    ("intro", [r"introducci[oó]n", r"introduction"]),
    ("audience", [r"¿?para qui[eé]n son estos tours", r"who are these tours for"]),
    ("unique", [r"¿?qu[eé] los hace [uú]nicos", r"what makes them different"]),
    ("features", [r"caracter[ií]sticas de nuestros tours", r"characteristics of our tours"]),
    ("which_tour", [r"¿?qu[eé] tour por .* es para ti", r"which .* tour is right for you"]),
    ("pros_cons", [r"pros y contras", r"pros and cons"]),
    ("tips", [r"consejos para disfrutar", r"tips"]),
    ("resources", [r"recursos recomendados", r"recommended resources"]),
    ("reviews", [r"reviews clientes", r"client reviews"]),
    ("blog", [r"art[ií]culos del blog relacionados", r"related blog articles"]),
    ("seo", [r"seo title and meta description"]),
    ("sources", [r"editorial sources"]),
]

FOOTNOTE_RE = re.compile(r"\s*(?:\[\d+\]\s*)+(?!\()")
EDITORIAL_RE = re.compile(r"^\*?\((nota|editorial note)\b", re.I)


def clean_inline(text: str) -> str:
    text = text.replace("\\|", "|").replace("\\.", ".").replace("\\-", "-")
    text = re.sub(r"(\d)\\\.", r"\1.", text)
    return text.strip()


def strip_footnotes(text: str) -> str:
    out = FOOTNOTE_RE.sub(" ", text)
    out = re.sub(r"\s+([.,;:])", r"\1", out)
    out = re.sub(r":\s*\.$", ".", out.strip())
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def heading_text(line: str) -> str:
    t = line.strip()
    t = re.sub(r"^>\s*", "", t)
    t = re.sub(r"^#+\s*", "", t)
    t = re.sub(r"^\d+\.\s+", "", t)
    t = t.strip("*").strip()
    t = re.sub(r"^\d+\.\s+", "", t).strip("*").strip()
    return t


def classify(line: str):
    t = heading_text(line).lower()
    if not t or len(t) > 120:
        return None
    # headings are short lines that are headings/bold/numbered in the docs
    if not re.match(r"^\s*(#|>?\s*\*\*|\d+\.\s+\*\*|\d+\.\s+[A-ZÁÉÍÓÚ¿])", line) and not line.strip().startswith("###"):
        return None
    for key, pats in SECTION_KEYS:
        for p in pats:
            if re.match(p, t):
                return key
    return None


def split_paragraphs(lines):
    paras, cur = [], []
    for raw in lines:
        line = raw.rstrip()
        stripped = re.sub(r"^>\s?", "", line.strip())
        if not stripped:
            if cur:
                paras.append(" ".join(cur).strip())
                cur = []
            continue
        cur.append(stripped)
    if cur:
        paras.append(" ".join(cur).strip())
    return [p for p in paras if p and not EDITORIAL_RE.match(p)]


def table_rows(lines):
    rows = []
    for line in lines:
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) or not c for c in cells):
            continue
        plain = [re.sub(r"[*✓✗]", "", c).strip().lower() for c in cells]
        if plain and plain[0] in ("característica", "characteristic", "pros"):
            continue
        rows.append(cells)
    return rows


def unbold_cell(cell: str) -> str:
    c = clean_inline(cell)
    c = re.sub(r"^[✓✗]\s*", "", c)
    if c.startswith("**") and c.endswith("**") and c.count("**") == 2:
        c = c[2:-2]
    return re.sub(r"^[✓✗]\s*", "", c).strip()


def lead_in(paragraph: str):
    """("Define tus intereses:", "rest") from "**1. Define tus intereses:** rest"."""
    p = clean_inline(paragraph)
    p = re.sub(r"^\d+\.\s+", "", p)
    m = re.match(r"^\*\*(?:\d+\.\s*)?(.+?)\*\*\s*(.*)$", p)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "", p


def link_tours(text: str, city: str, unmatched: list) -> str:
    for name, slug in TOUR_LINKS.get(city, []):
        if name not in text:
            continue
        if slug is None:
            unmatched.append(name)
            continue
        text = text.replace(name, f"[{name}](/tour/{slug})", 1)
    return text


def parse(path: Path, cfg: dict) -> dict:
    lines = path.read_text(encoding="utf-8").splitlines()
    zones = {"header": []}
    headings = {}
    current = "header"
    for line in lines:
        key = classify(line)
        if key and key not in zones:
            current = key
            zones[key] = []
            headings[key] = re.sub(r"\s*\((ejemplos|examples)[^)]*\)\s*$", "", heading_text(line), flags=re.I).strip()
            continue
        zones.setdefault(current, []).append(line)

    city = cfg["city"]
    unmatched: list = []
    out = {"city": city, "lang": cfg["lang"], "destination_slug": cfg["slug"], "page_slug": f"destination-{cfg['slug']}",
           "source_document": path.name, "sections": {}, "tag_posts": [], "unmatched_tours": unmatched}
    S = out["sections"]

    # header → SEO notes (URL + keywords), never published
    header = [clean_inline(p) for p in split_paragraphs(zones.get("header", []))]
    kw = [re.sub(r"\*", "", p) for p in header if re.search(r"keyword|principal|secundarias|primary|secondary|url", p, re.I)]

    h1_paras = split_paragraphs(zones.get("h1", []))
    h1 = re.sub(r"\*", "", clean_inline(h1_paras[0])) if h1_paras else ""

    intro = [strip_footnotes(clean_inline(p)) for p in split_paragraphs(zones.get("intro", []))]
    S["hero"] = {"body": cfg["country"], "title": cfg["hero_title"], "subtitle": cfg["tagline"]}
    S["intro"] = {"title": h1, "body": "\n\n".join(intro)}

    for key in ("audience", "unique"):
        paras = [strip_footnotes(clean_inline(p)) for p in split_paragraphs(zones.get(key, []))]
        S[key] = {"title": headings.get(key, ""), "body": "\n\n".join(paras)}

    rows = table_rows(zones.get("features", []))
    note = [strip_footnotes(clean_inline(p)) for p in split_paragraphs(zones.get("features", [])) if not p.startswith("|")]
    S["features"] = {"title": headings.get("features", ""), "body": "\n\n".join(note),
                     "items": [{"title": unbold_cell(r[0]), "body": strip_footnotes(unbold_cell(r[1]))} for r in rows if len(r) >= 2 and r[0]]}

    opts = []
    for p in split_paragraphs(zones.get("which_tour", [])):
        p = strip_footnotes(clean_inline(p))
        if cfg["lang"] == "ESP":
            lead, rest = lead_in(p)
            if not lead and ":" in p:
                lead, rest = p.split(":", 1)
                lead += ":"
            opts.append({"title": lead.strip(), "body": link_tours(rest.strip(), city, unmatched)})
        else:
            opts.append({"title": "", "body": link_tours(p, city, unmatched)})
    S["which_tour"] = {"title": headings.get("which_tour", ""), "items": opts}

    pc = table_rows(zones.get("pros_cons", []))
    pros = [unbold_cell(r[0]) for r in pc if r and r[0].strip()]
    cons = [unbold_cell(r[1]) for r in pc if len(r) > 1 and r[1].strip()]
    pc_heading = headings.get("pros_cons", "")
    S["pros"] = {"title": pc_heading, "subtitle": "Pros", "items": [{"title": x} for x in pros]}
    S["cons"] = {"subtitle": "Contras" if cfg["lang"] == "ESP" else "Cons", "items": [{"title": x} for x in cons]}

    tips = []
    for p in split_paragraphs(zones.get("tips", [])):
        lead, rest = lead_in(p)
        tips.append({"title": lead, "body": strip_footnotes(rest)})
    S["tips"] = {"title": headings.get("tips", ""), "items": tips}

    res = []
    for p in split_paragraphs(zones.get("resources", [])):
        p = strip_footnotes(clean_inline(p))
        m = re.match(r"^\*\*(.+?):?\*\*:?\s*(.*)$", p)
        if m:
            res.append({"title": m.group(1).rstrip(":").strip(), "body": m.group(2).strip()})
    S["resources"] = {"title": headings.get("resources", ""), "items": res}

    reviews, pending_quote = [], None
    for p in split_paragraphs(zones.get("reviews", [])):
        p = strip_footnotes(clean_inline(p))
        q = re.match(r'^["“](.+)["”]$', p)
        if q:
            pending_quote = q.group(1)
            continue
        a = re.match(r"^\*\*(.+?)\*\*\.?$", p)
        if a and pending_quote:
            reviews.append({"title": pending_quote, "subtitle": a.group(1)})
            pending_quote = None
    S["reviews"] = {"title": headings.get("reviews", ""), "items": reviews}

    ideas, related, cta = [], [], ""
    for p in split_paragraphs(zones.get("blog", [])):
        p = strip_footnotes(clean_inline(p))
        if "**Artículo:**" in p:
            ideas += [x.strip() for x in p.split("**Artículo:**") if x.strip()]
            continue
        if re.search(r"contact-us", p):
            cta = re.sub(r"\]\(https?://(?:www\.)?artchitectours\.com/contact-us/?\)", "](/contact)", p)
            continue
        m = re.match(r"^(?:\*\*Already published:\*\*\s*)?\[([^\]]+)\]\(([^)]+)\)\s*(?:[—–-]\s*(.*)|\.)?$", p)
        if m:
            slug_m = BLOG_SLUG_FROM_URL.match(m.group(2))
            slug = slug_m.group(1) if slug_m else ""
            related.append({"title": m.group(1), "link_url": f"/blog/{slug}", "body": (m.group(3) or "").strip()})
            if slug:
                out["tag_posts"].append(slug)
            continue
        if related and not related[-1]["body"]:
            related[-1]["body"] = p  # Helsinki: description paragraph after the link
    S["related_posts"] = {"title": headings.get("blog", ""), "items": related}
    if ideas:
        S["blog_ideas"] = {"body": "\n".join(f"- {i}" for i in ideas)}
    S["cta"] = {"body": cta} if cta else {}

    seo_title = seo_desc = ""
    for p in split_paragraphs(zones.get("seo", [])):
        p = clean_inline(p)
        m = re.match(r"^\*\*Title:\*\*\s*(.+)$", p)
        if m:
            seo_title = m.group(1).strip()
        m = re.match(r"^\*\*Meta Description:\*\*\s*(.+)$", p)
        if m:
            seo_desc = m.group(1).strip()
    proposed = False
    if not seo_title and city in PROPOSED_SEO:
        seo_title, seo_desc = PROPOSED_SEO[city]
        proposed = True
    S["seo"] = {"title": seo_title, "subtitle": seo_desc,
                "body": "\n".join(kw + ([f"Main keyword: {cfg['keyword']}"] if cfg.get("keyword") else []))}
    out["seo_proposed"] = proposed

    sources = [clean_inline(p) for p in split_paragraphs(zones.get("sources", []))]
    if sources:
        S["editor_notes"] = {"body": "Editorial sources:\n" + "\n".join(sources)}
    return out


def main():
    src = Path(sys.argv[1])
    out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "content"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, cfg in CITIES.items():
        data = parse(src / name, cfg)
        target = out_dir / f"{cfg['slug']}.{cfg['lang'].lower()}.json"
        target.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        s = data["sections"]
        print(f"{target.name:<22} H1={s['intro']['title'][:45]!r:<48} intro={len(s['intro']['body'].split(chr(10)+chr(10)))} "
              f"feat={len(s['features']['items'])} which={len(s['which_tour']['items'])} "
              f"pros={len(s['pros']['items'])}/cons={len(s['cons']['items'])} tips={len(s['tips']['items'])} "
              f"res={len(s['resources']['items'])} rev={len(s['reviews']['items'])} blog={len(s['related_posts']['items'])} "
              f"ideas={len(s.get('blog_ideas', {}).get('body', '').splitlines())} unmatched={data['unmatched_tours']}")


if __name__ == "__main__":
    main()
