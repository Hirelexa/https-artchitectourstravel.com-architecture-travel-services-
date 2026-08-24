"""
Generates a single .sql document containing the schema change and every
INSERT statement for the blog post migration (we_travel.blog_posts),
built from the live, already-migrated data in the database.

Usage (run from repo root):
    python backend/generate_blog_migration_sql.py
"""
import sys
import os
import datetime

sys.path.insert(0, os.getcwd())
import dotenv
dotenv.load_dotenv()

from backend.we_travel_service.app import db_config

OUTPUT_PATH = "db_backups/blog_posts_migration_2026-08-18.sql"

SCHEMA_SQL = """-- ---------------------------------------------------------------------
-- Schema change: extend we_travel.blog_posts for the WordPress blog
-- migration (artchitectours.com -> we_travel_service)
-- ---------------------------------------------------------------------
ALTER TABLE we_travel.blog_posts ADD COLUMN IF NOT EXISTS wp_post_id INTEGER UNIQUE;
ALTER TABLE we_travel.blog_posts ADD COLUMN IF NOT EXISTS categories VARCHAR;
ALTER TABLE we_travel.blog_posts ADD COLUMN IF NOT EXISTS author_name VARCHAR;
ALTER TABLE we_travel.blog_posts ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT now();
ALTER TABLE we_travel.blog_posts ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT now();
ALTER TABLE we_travel.blog_posts ALTER COLUMN author_id DROP NOT NULL;

TRUNCATE TABLE we_travel.blog_posts;
"""

COLUMNS = [
    "id", "wp_post_id", "title", "slug", "body", "excerpt", "cover_image",
    "categories", "tags", "author_name", "author_id", "is_published",
    "published_at", "created_at", "updated_at",
]


def main():
    raw_conn = db_config.engine.raw_connection()
    try:
        cur = raw_conn.cursor()
        cur.execute(
            f"SELECT {', '.join(COLUMNS)} FROM we_travel.blog_posts ORDER BY published_at"
        )
        rows = cur.fetchall()

        insert_template = (
            f"INSERT INTO we_travel.blog_posts ({', '.join(COLUMNS)}) "
            f"VALUES ({', '.join(['%s'] * len(COLUMNS))});"
        )

        os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
        with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
            f.write(
                "-- Blog post data migration\n"
                "-- Source: artchitectours.com WordPress export (wp_posts, post_type='post', post_status='publish')\n"
                "-- Target: we_travel.blog_posts\n"
                f"-- Generated: {datetime.datetime.utcnow().isoformat()}Z\n"
                f"-- Post count: {len(rows)}\n\n"
            )
            f.write(SCHEMA_SQL)
            f.write("\n-- ---------------------------------------------------------------------\n")
            f.write("-- Data\n")
            f.write("-- ---------------------------------------------------------------------\n\n")
            for row in rows:
                stmt = cur.mogrify(insert_template, row)
                if isinstance(stmt, bytes):
                    stmt = stmt.decode("utf-8")
                f.write(stmt + "\n")

        print(f"Wrote {len(rows)} INSERT statements to {OUTPUT_PATH}")
    finally:
        raw_conn.close()


if __name__ == "__main__":
    main()
