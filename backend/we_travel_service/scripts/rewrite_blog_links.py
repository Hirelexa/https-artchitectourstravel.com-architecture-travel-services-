"""
Blog article bodies: links to the old WordPress site → new site URLs
(client feedback 23/11 §5.2, follow-up B3).

Rewrites <a href> targets on www.artchitectours.com (and the .es/.fr/.cat/
.com.br city HUB pages) inside we_travel.blog_posts.body:
  /{post-slug}/                  → /blog/{post-slug}
  /tour/{wp-tour-slug}/          → /tour/{new tour slug}   (matched by the WordPress post id)
  /tour/{city-hub}/              → /destinations/{city}    (same table as the website's 301s)
  any other path in the 301 map  → its target (architectural-canvas src/lib/redirects.generated.ts)
New links are site-relative ("/blog/…") so they work on whatever domain the
site runs on. Links to artchitectourstravel.com (Trips website) are left alone.

SAFE BY DEFAULT — dry run; --apply writes (JSON backup first).

  python rewrite_blog_links.py --posts-json posts.json --trips-json trips.json \
      --redirects ../../../../architectural-canvas/src/lib/redirects.generated.ts \
      --wp-cache wp/all.json                     # offline dry run
  python rewrite_blog_links.py --apply --redirects … --wp-cache …   # database
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
HREF_RE = re.compile(r'(href\s*=\s*["\'])([^"\']+)(["\'])', re.I)
OLD_HOST_RE = re.compile(r"^https?://(?:www\.)?artchitectours\.(com|es|fr|cat|com\.br)(?=/|$)", re.I)
HUBS = {  # same as architectural-canvas src/lib/city-hub-redirects.ts
    "/tour/barcelona-tours": ("barcelona", "en"), "/tour/tours-en-barcelona": ("barcelona", "es"),
    "/tour/tours-in-seville": ("seville", "en"), "/tour/tours-en-sevilla": ("seville", "es"),
    "/tour/tours-in-madrid": ("madrid", "en"), "/tour/tours-en-madrid": ("madrid", "es"),
    "/tour/london-tours": ("london", "en"), "/tour/tours-en-londres": ("london", "es"),
    "/tour/lisbon-tours": ("lisbon", "en"), "/tour/tours-en-lisboa": ("lisbon", "es"),
    "/tour/tours-in-berlin": ("berlin", "en"), "/tour/tours-en-berlin": ("berlin", "es"),
    "/tour/tours-in-milan": ("milan", "en"), "/tour/tours-en-milan": ("milan", "es"),
    "/tour/helsinki-tours": ("helsinki", "en"), "/tour/tours-en-helsinki": ("helsinki", "es"),
}


def load_redirects(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    return {unquote(k).lower().rstrip("/"): v for k, v in re.findall(r'"(/[^"]*)":\s*"([^"]*)"', text)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--posts-json")
    ap.add_argument("--trips-json")
    ap.add_argument("--wp-cache", required=True, help="WordPress portfolio dump (import_language_content --wp-cache format)")
    ap.add_argument("--redirects", required=True, help="architectural-canvas src/lib/redirects.generated.ts")
    args = ap.parse_args(argv)

    redirects = load_redirects(Path(args.redirects))
    wp = json.loads(Path(args.wp_cache).read_text("utf-8"))
    wp_id_by_path = {urlsplit(i["link"]).path.rstrip("/").lower(): i["id"] for i in wp.get("com", [])}

    db = None
    if args.posts_json:
        raw = json.loads(Path(args.posts_json).read_text("utf-8"))
        posts = raw if isinstance(raw, list) else raw.get("data", [])
        traw = json.loads(Path(args.trips_json).read_text("utf-8"))
        trips = traw if isinstance(traw, list) else traw.get("data", [])
    else:
        sys.path.insert(0, str(HERE.parents[2]))
        from backend.we_travel_service.app.db_config import SessionLocal  # noqa: E402
        from backend.we_travel_service.app import models  # noqa: E402

        db = SessionLocal()
        rows = db.query(models.BlogPost).all()
        posts = [{"slug": r.slug, "body": r.body, "_row": r} for r in rows]
        trips = [{"slug": t.slug} for t in db.query(models.Trip).all()]

    post_slugs = {unquote(p["slug"]).lower(): p["slug"] for p in posts if p.get("slug")}
    tour_by_wp_id = {}
    for t in trips:
        m = re.search(r"-(\d{3,6})$", t.get("slug") or "")
        if m:
            tour_by_wp_id[int(m.group(1))] = t["slug"]

    stats = collections.Counter()
    unresolved = collections.Counter()

    def target_for(url: str) -> str | None:
        m = OLD_HOST_RE.match(url)
        if not m:
            return None
        parts = urlsplit(url)
        path = unquote(parts.path).rstrip("/").lower() or "/"
        if path.startswith("/wp-content/"):
            return None  # images/files: handled by migrate_legacy_images.py
        if path in HUBS:
            slug, loc = HUBS[path]
            return f"/es/destinations/{slug}" if loc == "es" else f"/destinations/{slug}"
        if m.group(1).lower() != "com":
            return None  # other language domains: no new page yet
        single = re.fullmatch(r"/([^/]+)", path)
        if single and single.group(1) in post_slugs:
            return f"/blog/{post_slugs[single.group(1)]}"
        if path.startswith("/tour/") and path in wp_id_by_path and wp_id_by_path[path] in tour_by_wp_id:
            return f"/tour/{tour_by_wp_id[wp_id_by_path[path]]}"
        if path in redirects:
            return redirects[path]
        if path in ("/", "/tours", "/destinations", "/blog", "/contact", "/about", "/events", "/reviews"):
            return path
        if path.startswith("/tour/"):
            # Old country / city overview pages without a page on the new site.
            return "/destinations"
        return None

    changed_posts, backup = 0, []
    for p in posts:
        body = p.get("body") or ""

        def sub(m: re.Match) -> str:
            url = m.group(2).strip()
            if not OLD_HOST_RE.match(url):
                return m.group(0)
            if urlsplit(url).path.startswith("/wp-content/"):
                return m.group(0)
            stats["old-domain links"] += 1
            new = target_for(url)
            if new:
                stats["rewritten"] += 1
                return f"{m.group(1)}{new}{m.group(3)}"
            unresolved[urlsplit(url).netloc + urlsplit(url).path] += 1
            return m.group(0)

        new_body = HREF_RE.sub(sub, body)
        if new_body != body:
            changed_posts += 1
            if db is not None:
                backup.append({"slug": p["slug"], "body": body})
                p["_row"].body = new_body

    travel = sum(len(re.findall(r'href=["\']https?://(?:www\.)?artchitectourstravel\.com', p.get("body") or "", re.I)) for p in posts)
    print(f"Posts scanned: {len(posts)}")
    print(f"Links to old Tours domains: {stats['old-domain links']}  → rewritten: {stats['rewritten']}  (in {changed_posts} posts)")
    print(f"Left unchanged (no new page): {sum(unresolved.values())}")
    for k, v in unresolved.most_common(15):
        print(f"   {v:>3} × {k}")
    print(f"Links to artchitectourstravel.com (Trips site, left as is): {travel}")
    (HERE / "rewrite-blog-links-unresolved.json").write_text(json.dumps(unresolved.most_common(), indent=1), "utf-8")

    if args.apply and db is not None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        (HERE / "backups").mkdir(exist_ok=True)
        (HERE / "backups" / f"blog-links-{stamp}.json").write_text(json.dumps(backup), "utf-8")
        db.commit()
        print(f"Applied. Backup: backups/blog-links-{stamp}.json")
    else:
        print("Dry run — nothing written.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
