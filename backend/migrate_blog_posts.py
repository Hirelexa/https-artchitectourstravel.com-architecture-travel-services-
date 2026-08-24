"""
One-off migration: import the client's WordPress blog posts (artchitectours.com)
from a mysqldump .sql file into we_travel_service's blog_posts table.

Usage (run from repo root):
    python backend/migrate_blog_posts.py [path/to/word_comupdate_dump.sql]

Reads wp_posts (post_type='post', post_status='publish'), joins wp_users for
the author display name, wp_postmeta '_thumbnail_id' + the matching
attachment's guid for the cover image, and wp_term_relationships /
wp_term_taxonomy / wp_terms for categories ('category') and tags ('post_tag').

This script DROPS and recreates we_travel.blog_posts first (per explicit
request to replace the old schema/data), then inserts the migrated rows.
"""
import sys
import os
import re
import datetime
from collections import defaultdict

sys.path.insert(0, os.getcwd())
import dotenv
dotenv.load_dotenv()

DEFAULT_SQL_PATH = (
    r"C:\Users\91850\OneDrive\Documents\Desktop\hirelexa\client_data"
    r"\word_comupdate_2026-08-18_22-47-46.sql"
)

# ---------------------------------------------------------------------------
# Generic mysqldump INSERT-statement parser
# ---------------------------------------------------------------------------

def iter_tuples(values_blob):
    i, n = 0, len(values_blob)
    while i < n:
        while i < n and values_blob[i] in " \n\t,":
            i += 1
        if i >= n or values_blob[i] != "(":
            break
        depth, start, in_str, j = 0, i, False, i
        while j < n:
            c = values_blob[j]
            if in_str:
                if c == "\\":
                    j += 2
                    continue
                if c == "'":
                    in_str = False
                j += 1
                continue
            if c == "'":
                in_str = True
                j += 1
                continue
            if c == "(":
                depth += 1
                j += 1
                continue
            if c == ")":
                depth -= 1
                j += 1
                if depth == 0:
                    break
                continue
            j += 1
        yield values_blob[start + 1:j - 1]
        i = j


def split_tuple(s):
    fields, buf, in_str, i, n = [], [], False, 0, len(s)
    while i < n:
        c = s[i]
        if in_str:
            if c == "\\" and i + 1 < n:
                buf.append(c)
                buf.append(s[i + 1])
                i += 2
                continue
            if c == "'":
                in_str = False
                buf.append(c)
                i += 1
                continue
            buf.append(c)
            i += 1
            continue
        if c == "'":
            in_str = True
            buf.append(c)
            i += 1
            continue
        if c == ",":
            fields.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(c)
        i += 1
    fields.append("".join(buf))
    return fields


def mysql_unescape(s):
    mapping = {"'": "'", '"': '"', "\\": "\\", "n": "\n", "r": "\r", "0": "\0", "Z": "\x1a", "t": "\t"}
    out, i, n = [], 0, len(s)
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n:
            out.append(mapping.get(s[i + 1], s[i + 1]))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def unquote(v):
    v = v.strip()
    if v == "NULL":
        return None
    if v.startswith("'") and v.endswith("'") and len(v) >= 2:
        return mysql_unescape(v[1:-1])
    return v


def parse_table(text, table_name, columns):
    pattern = re.compile(
        r"INSERT INTO `%s`[^V]*VALUES\s*(.*?);\n" % re.escape(table_name), re.DOTALL
    )
    rows = []
    for blob in pattern.findall(text):
        for tup in iter_tuples(blob):
            fields = split_tuple(tup)
            if len(fields) != len(columns):
                continue
            rows.append({col: unquote(val) for col, val in zip(columns, fields)})
    return rows


WP_POSTS_COLS = [
    "ID", "post_author", "post_date", "post_date_gmt", "post_content", "post_title",
    "post_excerpt", "post_status", "comment_status", "ping_status", "post_password",
    "post_name", "to_ping", "pinged", "post_modified", "post_modified_gmt",
    "post_content_filtered", "post_parent", "guid", "menu_order", "post_type",
    "post_mime_type", "comment_count",
]
WP_POSTMETA_COLS = ["meta_id", "post_id", "meta_key", "meta_value"]
WP_USERS_COLS = [
    "ID", "user_login", "user_pass", "user_nicename", "user_email", "user_url",
    "user_registered", "user_activation_key", "user_status", "display_name",
]
WP_TERM_RELATIONSHIPS_COLS = ["object_id", "term_taxonomy_id", "term_order"]
WP_TERM_TAXONOMY_COLS = ["term_taxonomy_id", "term_id", "taxonomy", "description", "parent", "count"]
WP_TERMS_COLS = ["term_id", "name", "slug", "term_group"]


def slugify(value):
    value = re.sub(r"[^a-zA-Z0-9\s-]", "", value).strip().lower()
    value = re.sub(r"[\s_-]+", "-", value)
    return value or "post"


def parse_wp_datetime(value):
    if not value or value.startswith("0000-00-00"):
        return None
    try:
        dt = datetime.datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        return dt.replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def load_dump(sql_path):
    with open(sql_path, encoding="utf-8", errors="replace") as f:
        text = f.read()

    print(f"Parsing {sql_path} ...")
    posts = parse_table(text, "wp_posts", WP_POSTS_COLS)
    postmeta = parse_table(text, "wp_postmeta", WP_POSTMETA_COLS)
    users = parse_table(text, "wp_users", WP_USERS_COLS)
    term_rels = parse_table(text, "wp_term_relationships", WP_TERM_RELATIONSHIPS_COLS)
    term_tax = parse_table(text, "wp_term_taxonomy", WP_TERM_TAXONOMY_COLS)
    terms = parse_table(text, "wp_terms", WP_TERMS_COLS)
    print(
        f"  wp_posts={len(posts)} wp_postmeta={len(postmeta)} wp_users={len(users)} "
        f"wp_term_relationships={len(term_rels)} wp_term_taxonomy={len(term_tax)} wp_terms={len(terms)}"
    )
    return posts, postmeta, users, term_rels, term_tax, terms


def build_blog_posts(sql_path):
    posts, postmeta, users, term_rels, term_tax, terms = load_dump(sql_path)

    posts_by_id = {p["ID"]: p for p in posts}
    attachments_guid = {
        p["ID"]: p["guid"] for p in posts if p["post_type"] == "attachment" and p.get("guid")
    }
    user_display_name = {u["ID"]: u["display_name"] for u in users}

    thumbnail_id_by_post = {
        m["post_id"]: m["meta_value"]
        for m in postmeta
        if m["meta_key"] == "_thumbnail_id" and m.get("meta_value")
    }

    term_name = {t["term_id"]: t["name"] for t in terms}
    taxonomy_by_ttid = {tt["term_taxonomy_id"]: (tt["taxonomy"], tt["term_id"]) for tt in term_tax}

    categories_by_post = defaultdict(list)
    tags_by_post = defaultdict(list)
    for rel in term_rels:
        tax_info = taxonomy_by_ttid.get(rel["term_taxonomy_id"])
        if not tax_info:
            continue
        taxonomy, term_id = tax_info
        name = term_name.get(term_id)
        if not name:
            continue
        if taxonomy == "category":
            categories_by_post[rel["object_id"]].append(name)
        elif taxonomy == "post_tag":
            tags_by_post[rel["object_id"]].append(name)

    published = [
        p for p in posts if p["post_type"] == "post" and p["post_status"] == "publish"
    ]

    seen_slugs = set()
    blog_posts = []
    for p in published:
        post_id = p["ID"]
        slug = p.get("post_name") or slugify(p["post_title"])
        base_slug = slug
        n = 2
        while slug in seen_slugs:
            slug = f"{base_slug}-{n}"
            n += 1
        seen_slugs.add(slug)

        thumb_id = thumbnail_id_by_post.get(post_id)
        cover_image = attachments_guid.get(thumb_id) if thumb_id else None

        blog_posts.append({
            "wp_post_id": int(post_id),
            "title": p["post_title"] or "",
            "slug": slug,
            "body": p["post_content"] or "",
            "excerpt": p["post_excerpt"] or None,
            "cover_image": cover_image,
            "categories": ", ".join(categories_by_post.get(post_id, [])) or None,
            "tags": ", ".join(tags_by_post.get(post_id, [])) or None,
            "author_name": user_display_name.get(p["post_author"]),
            "author_id": None,
            "is_published": True,
            "published_at": parse_wp_datetime(p["post_date_gmt"]) or parse_wp_datetime(p["post_date"]),
            "created_at": parse_wp_datetime(p["post_date_gmt"]) or parse_wp_datetime(p["post_date"]),
            "updated_at": parse_wp_datetime(p["post_modified_gmt"]) or parse_wp_datetime(p["post_modified"]),
        })
    return blog_posts


def main():
    sql_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SQL_PATH
    blog_posts = build_blog_posts(sql_path)
    print(f"Built {len(blog_posts)} published blog post records to migrate.")

    from backend.we_travel_service.app import db_config, models

    print("Dropping existing we_travel.blog_posts table (if any) ...")
    with db_config.engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE IF EXISTS we_travel.blog_posts CASCADE")

    print("Recreating tables from current models (adds the new schema) ...")
    db_config.Base.metadata.create_all(bind=db_config.engine)

    db = db_config.SessionLocal()
    try:
        for record in blog_posts:
            db.add(models.BlogPost(**record))
        db.commit()
        count = db.query(models.BlogPost).count()
        print(f"Inserted. we_travel.blog_posts now has {count} rows.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
