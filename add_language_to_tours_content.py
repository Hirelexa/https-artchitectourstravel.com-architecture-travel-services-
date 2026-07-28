import os
from urllib.parse import urlparse

import psycopg2
from dotenv import load_dotenv

load_dotenv()

TABLES = ["testimonials", "event_categories", "event_offers", "event_process_steps"]
SCHEMA = "tours"


def get_conn():
    database_url = os.getenv("TOURS_DATABASE_URL")
    if database_url:
        # strip the sqlalchemy driver suffix (postgresql+psycopg2://) for psycopg2
        url = database_url.replace("postgresql+psycopg2://", "postgresql://")
        parsed = urlparse(url)
        return psycopg2.connect(
            dbname=parsed.path.lstrip("/"),
            user=parsed.username,
            password=parsed.password,
            host=parsed.hostname,
            port=parsed.port or 5432,
        )

    return psycopg2.connect(
        dbname=os.getenv("POSTGRES_DB", "architectural_canvas"),
        user=os.getenv("POSTGRES_USER", "postgres"),
        password=os.getenv("POSTGRES_PASSWORD", "akarsh123"),
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=os.getenv("POSTGRES_PORT", "5432"),
    )


def run_migration():
    conn = get_conn()
    conn.autocommit = True
    cursor = conn.cursor()

    for table in TABLES:
        cursor.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s AND column_name = 'language';
            """,
            (SCHEMA, table),
        )
        if cursor.fetchone():
            print(f"Column 'language' already exists in '{SCHEMA}.{table}'. Skipping.")
            continue

        print(f"Adding 'language' column to '{SCHEMA}.{table}'...")
        cursor.execute(
            f"ALTER TABLE {SCHEMA}.{table} ADD COLUMN language VARCHAR(10) NOT NULL DEFAULT 'ENG';"
        )
        print(f"Done: '{SCHEMA}.{table}'.")

    cursor.close()
    conn.close()
    print("Migration complete.")


if __name__ == "__main__":
    run_migration()
