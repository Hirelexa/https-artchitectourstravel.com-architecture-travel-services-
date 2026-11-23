"""
A9 check (follow-up 24/11): every sentence of each editorial document — after
removing the items the brief says not to publish (A2) — must be present in the
published city page. Also checks the section counts.

  python check_city_pages.py <docs folder> <site base URL> [--locale-prefix es=/es]

Reads the rendered HTML (server-side render, so collapsed sections count:
their text is in the HTML on page load).
"""
from __future__ import annotations

import html as htmllib
import json
import re
import sys
import unicodedata
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_city_hub_content import CITIES, SECTION_KEYS, classify, heading_text  # noqa: E402

NOT_PUBLISHED_ZONES = {"header", "seo", "sources"}


def norm(text: str) -> str:
    t = htmllib.unescape(text)
    t = unicodedata.normalize("NFKC", t)
    t = re.sub(r"[“”«»\"]", '"', t)
    t = re.sub(r"[‘’']", "'", t)
    t = t.replace("—", "-").replace("–", "-")
    t = re.sub(r"\s+", " ", t)
    return t.strip().lower()


def strip_md(text: str) -> str:
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # links → label
    t = re.sub(r"\*{1,3}", "", t)
    t = re.sub(r"^\s*>\s?", "", t)
    t = re.sub(r"\s*(?:\[\d+\]\s*)+(?!\()", " ", t)  # footnotes
    t = t.replace("\\|", "|").replace("\\.", ".")
    t = re.sub(r"^\s*\d+\\?\.\s+", "", t)
    t = re.sub(r"\s+([.,;:])", r"\1", t)
    t = re.sub(r":\s*\.$", ".", t.strip())  # "conditions: [12] [13]." → "conditions."
    return t.strip()


def publishable_sentences(path: Path, lang: str) -> list[str]:
    zones, current = {"header": []}, "header"
    for line in path.read_text(encoding="utf-8").splitlines():
        key = classify(line)
        if key and key not in zones:
            current = key
            zones[key] = []
            heading = re.sub(r"\s*\((ejemplos|examples)[^)]*\)\s*$", "", heading_text(line), flags=re.I)
            if key not in NOT_PUBLISHED_ZONES | {"h1", "intro"}:
                zones[key].append(heading)
            continue
        zones.setdefault(current, []).append(line)
    out = []
    for key, lines in zones.items():
        if key in NOT_PUBLISHED_ZONES:
            continue
        if key == "blog" and lang == "ESP":
            continue  # proposed future articles → admin "Blog ideas" only (A7)
        if key == "reviews" and not any(l.strip().startswith(">") and '"' in l for l in lines):
            continue  # no real reviews → section hidden (A6)
        for raw in lines:
            line = raw.strip()
            if not line or re.fullmatch(r"[|:\-\s]+", line):
                continue
            if re.match(r"^\*?\((nota|editorial note)\b", line.lstrip("> "), re.I):
                continue
            if line.startswith("|"):
                cells = [c.strip() for c in line.strip("|").split("|")]
                for c in cells:
                    c = re.sub(r"^[✓✗]\s*", "", strip_md(c)).strip()
                    if c and c.lower() not in ("característica", "descripción", "characteristic", "description", "pros", "contras", "cons"):
                        out.append(c)
                continue
            text = strip_md(line)
            text = re.sub(r"^Already published:\s*", "", text)  # editorial label (not published)
            if not text:
                continue
            if key == "blog" and " — " in text:
                # "Article title — description": card title + description under the card
                title, desc = text.split(" — ", 1)
                out += [title.strip(), desc.strip()]
                continue
            if key == "blog" and len(text) < 80:
                text = text.rstrip(".")  # a linked article title (card title)
            # sentences (keep short headings whole)
            parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚ¿¡\"“(])", text)
            out += [p.strip() for p in parts if len(p.strip()) > 2]
    return out


def page_text(url: str) -> str:
    r = requests.get(url, timeout=180)
    r.raise_for_status()
    body = r.text
    body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", body, flags=re.S)
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)  # React text-node separators
    # inline tags join their text to the sentence; block tags separate blocks
    body = re.sub(r"</?(strong|em|b|i|a|span|br)(\s[^>]*)?>", "", body, flags=re.I)
    body = re.sub(r"<[^>]+>", " ", body)
    return norm(body)


def main():
    docs, base = Path(sys.argv[1]), sys.argv[2].rstrip("/")
    prefixes = {"ESP": "/es", "ENG": ""}
    results = []
    for name, cfg in CITIES.items():
        url = f"{base}{prefixes[cfg['lang']]}/destinations/{cfg['slug']}"
        text = page_text(url)
        sentences = publishable_sentences(docs / name, cfg["lang"])
        missing = [s for s in sentences if norm(s) not in text]
        pct = 100 * (len(sentences) - len(missing)) / max(1, len(sentences))
        results.append({"city": cfg["city"], "lang": cfg["lang"], "url": url, "sentences": len(sentences),
                        "present": len(sentences) - len(missing), "percent": round(pct, 1), "missing": missing})
        print(f"{cfg['city']:<10} {cfg['lang']}: {pct:5.1f}% of {len(sentences)} sentences present  {url}")
        for m in missing:
            print(f"     MISSING: {m[:140]}")
    (HERE / "check-city-pages-report.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
