"""
Loads the 8 city pages (follow-up 24/11, Part A), the shared "Our guides" block
and the marquee phrases (B8) into the Tours CMS, through its HTTP API.

  content/<slug>.<lang>.json  — built by build_city_hub_content.py from the
                                client's documents (one language per file)
  content/_shared.json        — shared guides text + marquee phrases

Rules
  * every write goes to ONE language with translate=false — no machine
    translation is created for the other languages (point 3.1 / brief A1);
  * city pages are "destination-<slug>" (protected: never auto-translated);
  * list sections (features, options, pros, cons, tips, resources, reviews,
    related posts) are replaced for that language on every run, so the script
    can be re-run safely;
  * blog posts named in a document (Milan, Helsinki) are tagged with the city
    through the we_travel admin API when --we-travel-api and --token are given.

SAFE BY DEFAULT — prints what it would do; pass --apply to write.

  python seed_city_hubs.py --cms-api http://localhost:8010/api            # dry run
  python seed_city_hubs.py --cms-api https://3-111-170-250.sslip.io/tours/api --apply \
      --we-travel-api https://3-111-170-250.sslip.io/we-travel/api/v1 --token <admin JWT>
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
CONTENT = HERE / "content"
LIST_SECTIONS = {"features", "which_tour", "pros", "cons", "tips", "resources", "reviews", "related_posts"}
FIELDS = ("title", "subtitle", "body", "image_url")
# Destination record slug (we_travel.destinations.slug) used for blog city tags.
TAG_SLUGS = {"milan": "milan-2", "helsinki": "helsinki", "barcelona": "barcelona-4", "london": "london-2",
             "madrid": "madrid-2", "seville": "seville", "lisbon": "lisbon", "berlin": "berlin"}


class Cms:
    def __init__(self, base: str, apply: bool):
        self.base = base.rstrip("/")
        self.apply = apply
        self.writes = 0

    def page(self, slug: str, lang: str) -> dict:
        r = requests.get(f"{self.base}/cms/pages/{slug}", params={"lang": lang}, timeout=60)
        r.raise_for_status()
        return r.json()

    def put_section(self, slug, key, lang, data):
        self.writes += 1
        if not self.apply:
            return
        r = requests.put(f"{self.base}/cms/pages/{slug}/sections/{key}", params={"lang": lang, "translate": "false"}, json=data, timeout=60)
        r.raise_for_status()

    def add_item(self, slug, key, lang, data):
        self.writes += 1
        if not self.apply:
            return {"id": None}
        r = requests.post(f"{self.base}/cms/pages/{slug}/sections/{key}/items", params={"lang": lang}, json=data, timeout=60)
        r.raise_for_status()
        return r.json()

    def update_item(self, slug, key, item_id, lang, data):
        self.writes += 1
        if not self.apply:
            return
        r = requests.put(f"{self.base}/cms/pages/{slug}/sections/{key}/items/{item_id}", params={"lang": lang}, json=data, timeout=60)
        r.raise_for_status()

    def delete_item(self, slug, key, item_id):
        self.writes += 1
        if not self.apply:
            return
        requests.delete(f"{self.base}/cms/pages/{slug}/sections/{key}/items/{item_id}", timeout=60).raise_for_status()


def own_items(page: dict, key: str):
    """Items that have text in this language (the ones this language owns)."""
    for sec in page.get("sections", []):
        if sec["section_key"] == key:
            return [i for i in sec.get("items", []) if any((i.get(f) or "").strip() for f in ("title", "subtitle", "body", "link_url"))]
    return []


def seed_city(cms: Cms, data: dict) -> dict:
    slug, lang = data["page_slug"], data["lang"]
    current = cms.page(slug, lang)
    counts = {}
    for key, sec in data["sections"].items():
        fields = {f: sec[f] for f in FIELDS if f in sec}
        if fields:
            cms.put_section(slug, key, lang, fields)
        if key in LIST_SECTIONS:
            for old in own_items(current, key):
                cms.delete_item(slug, key, old["id"])
            for i, item in enumerate(sec.get("items", [])):
                payload = {k: v for k, v in item.items() if v}
                payload["sort_order"] = i
                cms.add_item(slug, key, lang, payload)
            counts[key] = len(sec.get("items", []))
    return counts


def seed_shared(cms: Cms, shared: dict):
    for lang, g in shared["guides"].items():
        cms.put_section("city-pages-shared", "guides", lang, {"title": g["title"], "body": g["body"]})
    # Marquee (top strip + homepage strip): items are created in English, then
    # each language's own phrase is written over it (no machine translation kept).
    for key in ("header_marquee", "marquee"):
        cms.put_section("home", key, "ENG", {"media_json": json.dumps({"mode": "animated"})})
        current = cms.page("home", "ENG")
        # The marquee lists are fully owned by this seed: clear every item
        # (including rows left without English text by the old create bug).
        for sec in current.get("sections", []):
            if sec["section_key"] == key:
                for old in sec.get("items", []):
                    cms.delete_item("home", key, old["id"])
        phrases = shared["marquee"]
        for i, phrase in enumerate(phrases["ENG"]):
            created = cms.add_item("home", key, "ENG", {"title": phrase, "sort_order": i})
            for lang, values in phrases.items():
                if lang != "ENG" and created.get("id") is not None and i < len(values):
                    cms.update_item("home", key, created["id"], lang, {"title": values[i]})


def tag_posts(api: str, token: str, apply: bool, slug: str, posts: list[str]):
    tag = TAG_SLUGS.get(slug, slug)
    for post in posts:
        r = requests.get(f"{api.rstrip('/')}/cms/posts/{post}", timeout=60)
        if r.status_code != 200:
            print(f"   ! post {post} not found ({r.status_code})")
            continue
        cities = [c.strip() for c in (r.json().get("cities") or "").split(",") if c.strip()]
        if tag in cities:
            print(f"   = {post} already tagged {tag}")
            continue
        print(f"   + tag {post} → {tag}")
        if apply:
            requests.put(f"{api.rstrip('/')}/cms/posts/{post}", json={"cities": ",".join(cities + [tag])},
                         headers={"Authorization": f"Bearer {token}"}, timeout=60).raise_for_status()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cms-api", required=True, help="Tours CMS API base, e.g. https://…/tours/api")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", help="seed one city slug only")
    ap.add_argument("--skip-shared", action="store_true")
    ap.add_argument("--shared-only", action="store_true", help="only the shared guides block and the marquee")
    ap.add_argument("--we-travel-api", help="we_travel API base for blog city tags")
    ap.add_argument("--token", help="admin JWT for the we_travel API")
    args = ap.parse_args(argv)

    cms = Cms(args.cms_api, args.apply)
    for path in ([] if args.shared_only else sorted(CONTENT.glob("*.*.json"))):
        data = json.loads(path.read_text("utf-8"))
        if args.only and data["destination_slug"] != args.only:
            continue
        counts = seed_city(cms, data)
        print(f"{path.name:<22} → {data['page_slug']} [{data['lang']}] {counts}")
        if data.get("tag_posts"):
            if args.we_travel_api and args.token:
                tag_posts(args.we_travel_api, args.token, args.apply, data["destination_slug"], data["tag_posts"])
            else:
                print(f"   (blog tags not written — pass --we-travel-api and --token): {data['tag_posts']}")
    if not args.skip_shared and not args.only:
        seed_shared(cms, json.loads((CONTENT / "_shared.json").read_text("utf-8")))
        print("shared: city-pages-shared/guides (5 languages), home/header_marquee + home/marquee (5 languages)")
    print(f"{'Wrote' if args.apply else 'Would write'} {cms.writes} CMS changes.")
    if not args.apply:
        print("Dry run — re-run with --apply.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
