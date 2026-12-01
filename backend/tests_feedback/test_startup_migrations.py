"""Audit 30/11 B1: startup DDL must not be all-or-nothing.

One failing statement used to roll back every column add of the block, so
we_travel.blog_posts.cities was never created and /cms/posts returned 500.
"""
import os
import re
import sys

for _k in ("WE_TRAVEL_DB_USER", "WE_TRAVEL_DB_PASSWORD", "DB_USER", "DB_PASSWORD"):
    os.environ.setdefault(_k, "x")
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, _ROOT)

from sqlalchemy import create_engine, inspect, text  # noqa: E402

from backend.we_travel_service.app.startup_migrations import per_statement  # noqa: E402
from backend.we_travel_service.app import schemas  # noqa: E402


def _columns(engine, table):
    return {c["name"] for c in inspect(engine).get_columns(table)}


def test_failing_statement_does_not_block_later_ones(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE blog_posts (id INTEGER PRIMARY KEY, title TEXT)"))
        conn.execute(text("INSERT INTO blog_posts (id, title) VALUES (1, 'a')"))

    with per_statement(engine, "test migration") as conn:
        conn.execute(text("ALTER TABLE blog_posts ADD COLUMN excerpt TEXT"))
        conn.execute(text("UPDATE table_that_does_not_exist SET x = 1"))  # fails
        conn.execute(text("ALTER TABLE blog_posts ADD COLUMN cities TEXT"))
        conn.execute(text("UPDATE blog_posts SET cities = 'barcelona' WHERE id = 1"))

    assert {"excerpt", "cities"} <= _columns(engine, "blog_posts")
    with engine.connect() as c:
        assert c.execute(text("SELECT cities FROM blog_posts WHERE id = 1")).scalar() == "barcelona"
    assert len(conn.failed) == 1
    assert "table_that_does_not_exist" in conn.failed[0][0]


def test_production_entry_point_adds_every_we_travel_column_of_the_service_app():
    """Production runs the root main.py; the we_travel sub-app lifespan never
    fires there. Every column the service app adds must be added by main.py too
    (blog_posts.cities was only in app.py)."""
    pat = re.compile(r"ALTER TABLE (we_travel\.\w+) ADD COLUMN IF NOT EXISTS (\w+)")
    with open(os.path.join(_ROOT, "backend", "we_travel_service", "app", "app.py"), encoding="utf-8") as f:
        service_cols = set(pat.findall(f.read()))
    with open(os.path.join(_ROOT, "main.py"), encoding="utf-8") as f:
        main_cols = set(pat.findall(f.read()))
    assert ("we_travel.blog_posts", "cities") in main_cols
    assert service_cols - main_cols == set()


def test_blog_post_response_tolerates_null_text_columns():
    class Row:
        id = "p1"
        wp_post_id = None
        title = None
        slug = None
        body = None
        excerpt = None
        cover_image = None
        categories = None
        tags = None
        cities = None
        author_name = None
        author_id = None
        is_published = None
        published_at = None
        created_at = None
        updated_at = None

    out = schemas.BlogPostResponse.model_validate(Row())
    assert (out.title, out.slug, out.body, out.is_published) == ("", "", "", False)
    # Creating a post still requires the text fields.
    try:
        schemas.BlogPostCreate(title="t", slug="s")
    except Exception:
        pass
    else:
        raise AssertionError("BlogPostCreate must still require body")
