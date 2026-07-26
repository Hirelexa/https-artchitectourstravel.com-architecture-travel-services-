import os
import psycopg2
from dotenv import load_dotenv

# Load environmental configs
env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
load_dotenv(env_path)

def clear_database_data():
    import re
    db_url = os.getenv("DATABASE_URL")
    if db_url:
        m = re.match(r"postgresql(?:\+psycopg2)?://([^:]+):([^@]+)@([^:]+):(\d+)/(.+)", db_url)
        if m:
            user = m.group(1)
            password = m.group(2)
            host = m.group(3)
            port = m.group(4)
            dbname = m.group(5)
        else:
            user = os.getenv("POSTGRES_USER", "postgres")
            password = os.getenv("POSTGRES_PASSWORD", "akarsh123")
            host = os.getenv("POSTGRES_HOST", "localhost")
            port = os.getenv("POSTGRES_PORT", "5432")
            dbname = os.getenv("POSTGRES_DB", "ATT_DB")
    else:
        user = os.getenv("POSTGRES_USER", "postgres")
        password = os.getenv("POSTGRES_PASSWORD", "akarsh123")
        host = os.getenv("POSTGRES_HOST", "localhost")
        port = os.getenv("POSTGRES_PORT", "5432")
        dbname = os.getenv("POSTGRES_DB", "ATT_DB")

    print(f"Connecting to database: {dbname} on {host}:{port}...")

    try:
        conn = psycopg2.connect(
            dbname=dbname,
            user=user,
            password=password,
            host=host,
            port=port
        )
        conn.autocommit = True
        cursor = conn.cursor()

        tables_to_truncate = [
            # We Travel CRM & Opportunity Tables
            "we_travel.bookings",
            "we_travel.opportunity_trips",
            "we_travel.trip_packages",
            "we_travel.tours",
            "we_travel.trips",
            "we_travel.destinations",
            "we_travel.opportunities",
            "we_travel.activity_logs",
            "we_travel.crm_tasks",
            "we_travel.notes",
            "we_travel.contacts",

            # Trip Service Tables
            "trip.inquiries",
            "trip.newsletter_subscriptions",

            # Tours Service Tables
            "tours.inquiries",
            "tours.company_stats",
            "tours.event_process_steps",
            "tours.event_offers",
            "tours.event_categories",
            "tours.news_articles",
            "tours.blog_posts",
            "tours.testimonials",
            "tours.reviews",
            "tours.tours",
            "tours.destinations",
            "tours.page_galleries",

            # Brevo Services Tables
            "brevo.list_memberships",
            "brevo.contacts",
            "brevo.contact_lists",
            "brevo.contact_folders",
            "brevo.campaign_sends",
            "brevo.campaigns",
            "brevo.templates",
            "brevo.workflows",
            "brevo.automation_logs",
            "brevo.transactional_email_logs",
            "brevo.transactional_sms_logs"
        ]

        print("Truncating tables with cascade...")
        for table in tables_to_truncate:
            try:
                cursor.execute(f"TRUNCATE TABLE {table} CASCADE;")
                print(f"[OK] Successfully cleared: {table}")
            except Exception as table_err:
                print(f"[WARN] Could not clear {table}: {table_err}")

        cursor.close()
        conn.close()
        print("\nAll target tables cleared successfully. Database is now in a clean state for manual verification!")

    except Exception as e:
        print(f"Critical error connecting to database: {e}")

if __name__ == "__main__":
    clear_database_data()
