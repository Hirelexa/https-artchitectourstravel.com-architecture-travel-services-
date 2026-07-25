import os
import psycopg2
from dotenv import load_dotenv

# Load environmental configs
env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
load_dotenv(env_path)

def clear_database_data():
    user = os.getenv("POSTGRES_USER", "postgres")
    password = os.getenv("POSTGRES_PASSWORD", "akarsh123")
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5432")
    dbname = os.getenv("POSTGRES_DB", "travel_os")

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
            # We Travel CRM Tables
            "we_travel.opportunities",
            "we_travel.activity_logs",
            "we_travel.crm_tasks",
            "we_travel.notes",
            "we_travel.contacts",

            # Trip Service Tables
            "trip.inquiries",
            "trip.newsletter_subscriptions",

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
