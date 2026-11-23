"""
Legacy image migration (client feedback 23/11 §2.1 + §2.2).

Problem
  * Almost every catalogue / blog image is still hot-linked from the old
    WordPress installs (www.artchitectours.com, artchitectourstravel.com,
    artchitectours.es / .fr / .cat). When those servers are switched off the new
    site would lose its pictures.
  * The original importer stored WordPress *resized copies* for many tour
    galleries (``…-300x200.jpg``, ``…-1024x683.jpg``) instead of the original
    upload, so they look blurry when shown in large containers.

What this script does
  1. Collects every image URL that points at a legacy host from:
       we_travel.trips.cover_image, we_travel.trips.trip_metadata (gallery etc.),
       we_travel.destinations.cover_image, we_travel.blog_posts.cover_image,
       <img src/srcset> inside we_travel.blog_posts.body and
       we_travel.destinations.description,
       tours.destinations.image_url / description,
       tours.cms_sections(.image_url), tours.cms_section_items(.image_url) and
       their *_translations tables.
  2. Resolves the ORIGINAL upload for WordPress resized copies by removing the
     ``-<w>x<h>`` suffix (and ``-scaled``) and checking that the original exists;
     otherwise the largest available file is kept.
  3. Downloads the original bytes unchanged (no re-encoding, no resizing — the
     website's optimizer produces the responsive sizes) and stores them on the
     new platform via ``app.media_storage.store_bytes`` (Cloudinary).
  4. Rewrites every occurrence of the old URL (and its resized variants) in
     the columns above.
  5. Writes a CSV report: old URL, original URL, new URL, pixel size, bytes,
     whether the ORIGINAL itself is low resolution (< --min-width px), and where
     the image is used.

SAFE BY DEFAULT — nothing is uploaded or written unless --apply is passed.
--apply writes a JSON backup of every row it changes before committing, and
keeps a resumable URL map (migrated-images-map.json) so it can be re-run.

Usage (from the repository root, with the service's normal .env / DATABASE_URL)
  python -m backend.we_travel_service.scripts.migrate_legacy_images             # dry run
  python -m backend.we_travel_service.scripts.migrate_legacy_images --measure   # + pixel sizes
  python -m backend.we_travel_service.scripts.migrate_legacy_images --apply     # migrate

  --apply refuses to run without Cloudinary credentials (local disk on the
  container does not survive a redeploy).
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

import requests

LEGACY_HOSTS = {
    "www.artchitectours.com",
    "artchitectours.com",
    "www.artchitectourstravel.com",
    "artchitectourstravel.com",
    "www.artchitectours.es",
    "artchitectours.es",
    "www.artchitectours.fr",
    "artchitectours.fr",
    "www.artchitectours.cat",
    "artchitectours.cat",
    "www.artchitectours.com.br",
    "artchitectours.com.br",
}

IMG_EXT = r"(?:jpe?g|png|webp|gif|avif)"
# Any absolute URL to an image file on a legacy host.
URL_RE = re.compile(
    r"https?://(?:www\.)?artchitectours(?:travel)?\.(?:com\.br|com|es|fr|cat)/[^\s\"'<>)]+?\." + IMG_EXT,
    re.I,
)
SIZE_SUFFIX_RE = re.compile(r"-(\d{2,5})x(\d{2,5})(?=\." + IMG_EXT + r"$)", re.I)
SCALED_RE = re.compile(r"-scaled(?=\." + IMG_EXT + r"$)", re.I)

UA = {"User-Agent": "Mozilla/5.0 (compatible; ArtchitectoursMigration/1.0)"}
HERE = Path(__file__).resolve().parent
MAP_FILE = HERE / "migrated-images-map.json"


def normalise(url: str) -> str:
    """https + no query/fragment, so http/https duplicates collapse."""
    parts = urlsplit(url.strip())
    return urlunsplit(("https", parts.netloc.lower(), parts.path, "", ""))


def original_candidates(url: str) -> List[str]:
    """Most-preferred first: original upload, '-scaled' upload, then the URL itself."""
    base = normalise(url)
    out: List[str] = []
    stripped = SIZE_SUFFIX_RE.sub("", base)
    if stripped != base:
        out.append(stripped)
        out.append(SCALED_RE.sub("", stripped))
    unscaled = SCALED_RE.sub("", base)
    if unscaled != base:
        out.append(unscaled)
    out.append(base)
    seen, uniq = set(), []
    for u in out:
        if u not in seen:
            seen.add(u)
            uniq.append(u)
    return uniq


def http_get(url: str, timeout: int = 60) -> Optional[bytes]:
    for attempt in range(3):
        try:
            res = requests.get(url, headers=UA, timeout=timeout)
            if res.status_code == 200 and res.headers.get("content-type", "").startswith("image/"):
                return res.content
            if res.status_code in (403, 404, 410):
                return None
        except requests.RequestException:
            pass
        time.sleep(1.5 * (attempt + 1))
    return None


def http_exists(url: str) -> bool:
    try:
        res = requests.head(url, headers=UA, timeout=30, allow_redirects=True)
        if res.status_code == 405:
            res = requests.get(url, headers=UA, timeout=30, stream=True)
        return res.status_code == 200 and res.headers.get("content-type", "").startswith("image/")
    except requests.RequestException:
        return False


def pixel_size(data: bytes) -> Tuple[Optional[int], Optional[int]]:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            return im.size
    except Exception:  # noqa: BLE001
        return (None, None)


# ---------------------------------------------------------------------------
# Column registry: (label, select SQL, update SQL, kind)
#   kind "url"  — the column holds a single URL
#   kind "text" — free text / HTML / JSON in which URLs are replaced
# ---------------------------------------------------------------------------
COLUMNS = [
    ("we_travel.trips.cover_image", "trips", "id", "cover_image", "url"),
    ("we_travel.trips.trip_metadata", "trips", "id", "trip_metadata", "text"),
    ("we_travel.destinations.cover_image", "destinations", "id", "cover_image", "url"),
    ("we_travel.destinations.description", "destinations", "id", "description", "text"),
    ("we_travel.blog_posts.cover_image", "blog_posts", "id", "cover_image", "url"),
    ("we_travel.blog_posts.body", "blog_posts", "id", "body", "text"),
    ("tours.destinations.image_url", "tours.destinations", "id", "image_url", "url"),
    ("tours.destinations.description", "tours.destinations", "id", "description", "text"),
    ("tours.cms_sections.image_url", "tours.cms_sections", "id", "image_url", "url"),
    ("tours.cms_sections.body", "tours.cms_sections", "id", "body", "text"),
    ("tours.cms_section_items.image_url", "tours.cms_section_items", "id", "image_url", "url"),
    ("tours.cms_section_translations.image_url", "tours.cms_section_translations", "id", "image_url", "url"),
    ("tours.cms_section_translations.body", "tours.cms_section_translations", "id", "body", "text"),
    ("tours.cms_section_item_translations.image_url", "tours.cms_section_item_translations", "id", "image_url", "url"),
]


def table_exists(conn, table: str) -> bool:
    from sqlalchemy import text

    schema, _, name = table.rpartition(".")
    q = "SELECT 1 FROM information_schema.tables WHERE table_name = :n" + (" AND table_schema = :s" if schema else "")
    params = {"n": name, **({"s": schema} if schema else {})}
    return conn.execute(text(q), params).first() is not None


def collect(conn) -> Dict[str, Dict[str, object]]:
    """URL (normalised) -> {'raw': set(raw spellings), 'used_in': set(labels)}."""
    from sqlalchemy import text

    found: Dict[str, Dict[str, object]] = {}
    for label, table, pk, col, _kind in COLUMNS:
        if not table_exists(conn, table):
            print(f"  skip {label} (table not found)")
            continue
        rows = conn.execute(text(f"SELECT {pk}, {col} FROM {table} WHERE {col} IS NOT NULL")).fetchall()
        for _id, value in rows:
            for raw in URL_RE.findall(str(value)):
                if urlsplit(raw).netloc.lower() not in LEGACY_HOSTS:
                    continue
                entry = found.setdefault(normalise(raw), {"raw": set(), "used_in": set()})
                entry["raw"].add(raw)  # type: ignore[union-attr]
                entry["used_in"].add(label)  # type: ignore[union-attr]
    return found


def rewrite(conn, url_map: Dict[str, str], backup: List[dict]) -> int:
    """Replace every raw spelling of a migrated URL. Returns changed row count."""
    from sqlalchemy import text

    changed = 0
    for label, table, pk, col, _kind in COLUMNS:
        if not table_exists(conn, table):
            continue
        rows = conn.execute(text(f"SELECT {pk}, {col} FROM {table} WHERE {col} IS NOT NULL")).fetchall()
        for row_id, value in rows:
            original = str(value)

            def sub(m: re.Match) -> str:
                return url_map.get(normalise(m.group(0)), m.group(0))

            updated = URL_RE.sub(sub, original)
            if updated != original:
                backup.append({"column": label, "id": row_id, "value": original})
                conn.execute(text(f"UPDATE {table} SET {col} = :v WHERE {pk} = :id"), {"v": updated, "id": row_id})
                changed += 1
    return changed


def main(argv: Optional[Iterable[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="upload to Cloudinary and rewrite the database")
    ap.add_argument("--measure", action="store_true", help="dry run: download originals to report pixel sizes")
    ap.add_argument("--min-width", type=int, default=1200, help="originals narrower than this are reported as low-res")
    ap.add_argument("--limit", type=int, default=0, help="process only N URLs (testing)")
    ap.add_argument("--report", default=str(HERE / "migrate-legacy-images-report.csv"))
    args = ap.parse_args(list(argv) if argv is not None else None)

    sys.path.insert(0, str(HERE.parents[2]))
    from backend.we_travel_service.app.db_config import engine  # noqa: E402
    from backend.we_travel_service.app import media_storage  # noqa: E402

    if args.apply and not media_storage.cloudinary_enabled():
        print("Refusing to --apply: Cloudinary credentials are not configured (CLOUDINARY_*).")
        return 2

    url_map: Dict[str, str] = json.loads(MAP_FILE.read_text("utf-8")) if MAP_FILE.exists() else {}

    with engine.connect() as conn:
        print("Collecting legacy image URLs…")
        found = collect(conn)
    urls = sorted(found)
    if args.limit:
        urls = urls[: args.limit]
    print(f"{len(found)} distinct legacy image URLs ({len(urls)} to process)")

    report_rows = []
    for i, url in enumerate(urls, 1):
        info = found[url]
        candidates = original_candidates(url)
        resized = candidates[0] != url
        new_url = url_map.get(url, "")
        chosen, data = url, None
        if args.apply or args.measure:
            for cand in candidates:
                data = http_get(cand)
                if data:
                    chosen = cand
                    break
        else:
            for cand in candidates:
                if cand == url or http_exists(cand):
                    chosen = cand
                    break
        width, height = pixel_size(data) if data else (None, None)
        if args.apply and data and not new_url:
            ext = "." + chosen.rsplit(".", 1)[-1].lower()
            new_url = media_storage.store_bytes(data, ext, host="", proto="https")
            if new_url.startswith("https://res.cloudinary.com"):
                url_map[url] = new_url
                for raw in info["raw"]:  # type: ignore[union-attr]
                    url_map[normalise(str(raw))] = new_url
                MAP_FILE.write_text(json.dumps(url_map, indent=1), "utf-8")
            else:
                new_url = ""
        report_rows.append(
            {
                "old_url": url,
                "was_resized_copy": "yes" if resized else "no",
                "original_url": chosen,
                "new_url": new_url,
                "width": width or "",
                "height": height or "",
                "bytes": len(data) if data else "",
                "original_low_res": "yes" if (width and width < args.min_width) else ("" if width is None else "no"),
                "status": "migrated" if new_url else ("missing" if (args.apply or args.measure) and not data else "pending"),
                "used_in": "; ".join(sorted(info["used_in"])),  # type: ignore[arg-type]
            }
        )
        if i % 25 == 0:
            print(f"  {i}/{len(urls)}")

    with open(args.report, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(report_rows[0].keys()) if report_rows else ["old_url"])
        writer.writeheader()
        writer.writerows(report_rows)
    print(f"Report: {args.report}")

    if args.apply and url_map:
        backup: List[dict] = []
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        bdir = HERE / "backups"
        bdir.mkdir(exist_ok=True)
        with engine.begin() as conn:
            changed = rewrite(conn, url_map, backup)
            # Backup is on disk before the transaction commits.
            (bdir / f"legacy-images-{stamp}.json").write_text(json.dumps(backup, default=str), "utf-8")
        print(f"Rewrote {changed} rows (backup: backups/legacy-images-{stamp}.json)")
    else:
        print("Dry run — nothing uploaded or written. Re-run with --apply to migrate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
