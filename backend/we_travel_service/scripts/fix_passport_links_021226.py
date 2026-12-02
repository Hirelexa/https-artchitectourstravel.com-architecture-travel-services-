"""
Client feedback 02/12 §1.3 — "The passport should not link to an external
passport website where users have to fill in another form. Being part of the
club gives you the passport. The form should be to get into the club."

Points every stored link to a passport registration page at the Architecture
Trips Club membership form instead:

  * we_travel.blog_posts.body (Tours website blog, WordPress export): links to
    https://artchitectourstravel.com/passport-artchitectours/ — the old
    WordPress page with its own Caldera "Passport Artchitectours" form — become
    {TRIPS_SITE_URL}/club#join. Three posts on 02/12/2026:
    artchitectours-passport-exclusive-benefits, artchitectours-20th-anniversary,
    artificial-intelligence-heritage-conservation. In the passport post, the
    two sentences that ask readers to "complete the form" / "Register" are
    reworded to say the Passport comes with the Club membership.
  * Trips CMS (cms_sections / cms_section_items and their ENG/ESP/FRA
    translations): any link field, menu JSON entry or <a href> pointing at a
    passport page, "/contact#passport" (the retired Contact-page passport
    form) or "/passport…" becomes "/club#join". None found on 02/12/2026 in the
    public pages club, contact, global-header, global-footer, home — the
    check is there so a later admin edit cannot bring the link back unnoticed.

The websites already apply the same rule at render time (trips:
src/lib/clubPassport.ts, tours: src/lib/passport.ts); this script fixes the
stored content so the admin sees the right links too. Nothing is deleted: the
retired "passport" CMS form and the Contact-page passport sections (still used
by the Club page for the discount tiers and picture) are left as they are.

SAFE BY DEFAULT — dry run; --apply writes (JSON backup of every changed row first).

    # offline dry run on JSON downloaded from the public API
    python fix_passport_links_021226.py --posts-json posts.json --pages-json-dir live/
    # on the server (DATABASE_URL from backend/.env)
    python backend/we_travel_service/scripts/fix_passport_links_021226.py
    python backend/we_travel_service/scripts/fix_passport_links_021226.py --apply
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]

CLUB_FORM_PATH = "/club#join"
PASSPORT_WORD = re.compile(r"passport|pasaporte|passeport|passaporte|passaport", re.I)
# First path segment of a passport registration page (optionally after a language prefix).
PASSPORT_PATH = re.compile(
    r"^/(?:(?:en|es|fr|pt|ca)/)?(?:passport|pasaporte|passeport|passaporte|passaport)(?:-[a-z0-9-]*)?/?$", re.I
)
OLD_HOSTS = re.compile(r"^(?:www\.)?(?:artchitectourstravel\.com|artchitectours\.(?:com|es|fr|cat|com\.br))$", re.I)
HREF_RE = re.compile(r'(href\s*=\s*["\'])([^"\']+)(["\'])', re.I)

# Passport post (EN): wording that sends readers to "the form" → the Club. Exact
# HTML of the WordPress export; {a} is the opening <a …> tag (href already rewritten).
PHRASES = [
    (
        re.compile(r"Registration is simple\. Visit (<a [^>]*>)this link</a> and complete the form\.", re.I),
        r"The passport comes with the Architecture Trips Club membership: \1apply to join the Club</a> "
        r"and we will send it to you — there is no separate registration.",
    ),
    (
        re.compile(r"(<a [^>]*club#join[^>]*>)Register</a> now", re.I),
        r"\1Join the Architecture Trips Club</a> now",
    ),
]


def is_passport_link(url: str) -> bool:
    """A link to a passport registration page / section (never a page of the Club itself)."""
    value = (url or "").strip()
    if not value or not PASSPORT_WORD.search(value):
        return False
    if value.startswith("#"):
        return False  # in-page anchor (e.g. the Club page's own #passport block)
    parts = urlsplit(value if not value.startswith("//") else f"https:{value}")
    if parts.scheme and parts.scheme not in ("http", "https"):
        return False
    if parts.netloc and not OLD_HOSTS.match(parts.netloc) and not parts.netloc.endswith(".vercel.app"):
        return False  # some other website (e.g. a government passport page)
    path = unquote(parts.path or "/")
    if re.match(r"^/club/?$", path, re.I):
        return False
    if PASSPORT_PATH.match(path):
        return True
    # "/contact#passport": the retired Contact-page passport form.
    return bool(re.match(r"^/contact/?$", path, re.I) and PASSPORT_WORD.search(parts.fragment or ""))


def rewrite_html(html: str, target: str) -> tuple[str, int]:
    count = 0

    def sub(m: re.Match) -> str:
        nonlocal count
        if is_passport_link(m.group(2)):
            count += 1
            return f"{m.group(1)}{target}{m.group(3)}"
        return m.group(0)

    new = HREF_RE.sub(sub, html or "")
    if count:
        for pattern, repl in PHRASES:
            new = pattern.sub(repl, new)
    return new, count


def rewrite_value(value, target: str):
    """Returns (new_value, n_changes) for a CMS text field: plain link, menu JSON or HTML."""
    if not isinstance(value, str) or not value or not PASSPORT_WORD.search(value):
        return value, 0
    stripped = value.strip()
    if is_passport_link(stripped) and not re.search(r"\s", stripped):
        return target, 1
    if stripped.startswith(("[", "{")):
        try:
            data = json.loads(stripped)
        except ValueError:
            data = None
        if data is not None:
            n = 0

            def walk(node):
                # Menu entries look like {"label": …, "to": "/club#privileges"} (optional "hash").
                nonlocal n
                if isinstance(node, dict):
                    for k, v in list(node.items()):
                        if k in ("to", "href", "url", "link", "linkUrl", "link_url") and isinstance(v, str):
                            hash_ = node.get("hash") if k == "to" else None
                            full = f"{v}#{hash_}" if hash_ and "#" not in v else v
                            if is_passport_link(full):
                                node[k] = target
                                if k == "to":
                                    node.pop("hash", None)
                                n += 1
                        else:
                            walk(v)
                elif isinstance(node, list):
                    for v in node:
                        walk(v)

            walk(data)
            if n:
                return json.dumps(data, ensure_ascii=False), n
    return rewrite_html(value, target)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    ap.add_argument("--posts-json", help="offline: /we-travel/api/v1/cms/posts?limit=1000 dump")
    ap.add_argument("--pages-json-dir", help="offline: folder of page_<slug>_<LANG>.json (public CMS API)")
    ap.add_argument(
        "--trips-site-url",
        default=os.getenv("TRIPS_SITE_URL", "https://artchitectours-grid-journey.vercel.app"),
        help="origin of the Trips website for links from the Tours blog (default: $TRIPS_SITE_URL)",
    )
    args = ap.parse_args(argv)
    blog_target = f"{args.trips_site_url.rstrip('/')}{CLUB_FORM_PATH}"
    plan: list[tuple[str, str, str, str]] = []
    backup: list[dict] = []

    def note(where: str, field: str, before: str, after: str):
        snippet = lambda s: re.sub(r"\s+", " ", str(s))[:140]
        plan.append((where, field, snippet(before), snippet(after)))

    offline = bool(args.posts_json or args.pages_json_dir)
    if offline:
        if args.posts_json:
            raw = json.loads(Path(args.posts_json).read_text("utf-8"))
            for p in raw if isinstance(raw, list) else raw.get("data", []):
                new, n = rewrite_html(p.get("body") or "", blog_target)
                if n:
                    note(f"blog_posts/{p.get('slug')}", f"body ({n} link(s))", "artchitectourstravel.com/passport-artchitectours", blog_target)
        if args.pages_json_dir:
            for f in sorted(Path(args.pages_json_dir).glob("page_*.json")):
                page = json.loads(f.read_text("utf-8"))
                for sec in page.get("sections", []):
                    for field in ("title", "subtitle", "body", "image_url", "media_json"):
                        new, n = rewrite_value(sec.get(field), CLUB_FORM_PATH)
                        if n:
                            note(f"{f.stem}/{sec.get('section_key')}", field, sec.get(field), new)
                    for it in sec.get("items", []):
                        for field in ("title", "subtitle", "body", "image_url", "link_url"):
                            new, n = rewrite_value(it.get(field), CLUB_FORM_PATH)
                            if n:
                                note(f"{f.stem}/{sec.get('section_key')}/item:{it.get('title')}", field, it.get(field), new)
        for row in plan:
            print(" | ".join(row))
        print(f"\nOffline dry run: {len(plan)} change(s) would be made.")
        return 0

    sys.path.insert(0, str(REPO_ROOT))
    try:
        from dotenv import load_dotenv

        load_dotenv(REPO_ROOT / "backend" / ".env")
        load_dotenv(REPO_ROOT / ".env")
    except ImportError:
        pass
    from backend.we_travel_service.app import models  # noqa: E402
    from backend.we_travel_service.app.db_config import SessionLocal  # noqa: E402

    db = SessionLocal()
    try:
        # 1. Tours blog posts → absolute Trips Club URL (different website).
        for row in db.query(models.BlogPost).all():
            new, n = rewrite_html(row.body or "", blog_target)
            if n:
                note(f"blog_posts/{row.slug}", f"body ({n} link(s))", "artchitectourstravel.com/passport-artchitectours", blog_target)
                backup.append({"table": "blog_posts", "id": row.id, "field": "body", "value": row.body})
                row.body = new

        # 2. Trips CMS → site-relative Club form.
        def fix(obj, table: str, where: str, fields):
            for field in fields:
                before = getattr(obj, field, None)
                new, n = rewrite_value(before, CLUB_FORM_PATH)
                if n:
                    note(where, field, before, new)
                    backup.append({"table": table, "id": obj.id, "field": field, "value": before})
                    setattr(obj, field, new)

        pages = {p.id: p.slug for p in db.query(models.CmsPage).all()}
        sections = {s.id: s for s in db.query(models.CmsSection).all()}
        for s in sections.values():
            fix(s, "cms_sections", f"{pages.get(s.page_id)}/{s.section_key}", ("title", "subtitle", "body", "image_url", "media_json"))
        for tr in db.query(models.CmsSectionTranslation).all():
            s = sections.get(tr.section_id)
            fix(tr, "cms_section_translations", f"{pages.get(s.page_id) if s else '?'}/{s.section_key if s else '?'} [{tr.language}]",
                ("title", "subtitle", "body", "image_url"))
        items = {i.id: i for i in db.query(models.CmsSectionItem).all()}
        for it in items.values():
            s = sections.get(it.section_id)
            fix(it, "cms_section_items", f"{pages.get(s.page_id) if s else '?'}/{s.section_key if s else '?'}/item:{it.title}",
                ("title", "subtitle", "body", "image_url", "link_url"))
        for tr in db.query(models.CmsSectionItemTranslation).all():
            it = items.get(tr.item_id)
            s = sections.get(it.section_id) if it else None
            fix(tr, "cms_section_item_translations",
                f"{pages.get(s.page_id) if s else '?'}/{s.section_key if s else '?'}/item:{it.title if it else '?'} [{tr.language}]",
                ("title", "subtitle", "body", "image_url", "link_url"))

        for row in plan:
            print(" | ".join(row))
        if not args.apply:
            db.rollback()
            print(f"\nDry run: {len(plan)} change(s). Nothing written — re-run with --apply.")
            return 0
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        (HERE / "backups").mkdir(exist_ok=True)
        backup_file = HERE / "backups" / f"passport-links-{stamp}.json"
        backup_file.write_text(json.dumps(backup, ensure_ascii=False, default=str), "utf-8")
        db.commit()
        print(f"\nApplied {len(plan)} change(s). Backup: {backup_file}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
