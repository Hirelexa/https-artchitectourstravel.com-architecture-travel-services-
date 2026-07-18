import os
import psycopg2
from dotenv import load_dotenv

# Load env variables
load_dotenv()

def run_migration():
    user = os.getenv("POSTGRES_USER", "postgres")
    password = os.getenv("POSTGRES_PASSWORD", "akarsh123")
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5432")
    db_name = os.getenv("POSTGRES_DB", "travel_os")

    print(f"Connecting to database '{db_name}' at {host}:{port} as user '{user}'...")
    try:
        conn = psycopg2.connect(
            dbname=db_name,
            user=user,
            password=password,
            host=host,
            port=port
        )
        conn.autocommit = True
        cursor = conn.cursor()

        # Check if is_featured column exists in we_travel.destinations
        cursor.execute("""
            SELECT column_name 
            FROM information_schema.columns 
            WHERE table_schema = 'we_travel' 
              AND table_name = 'destinations' 
              AND column_name = 'is_featured';
        """)
        exists = cursor.fetchone()

        if not exists:
            print("Column 'is_featured' does not exist in 'we_travel.destinations'. Adding it...")
            cursor.execute("ALTER TABLE we_travel.destinations ADD COLUMN is_featured BOOLEAN DEFAULT FALSE;")
            # Update existing destinations to false (default)
            cursor.execute("UPDATE we_travel.destinations SET is_featured = FALSE WHERE is_featured IS NULL;")
            print("Migration successful! Column 'is_featured' added.")
        else:
            print("Column 'is_featured' already exists in 'we_travel.destinations'. Skipping.")

        # Check in tours.destinations as well, just in case (optional, but good practice)
        cursor.execute("""
            SELECT column_name 
            FROM information_schema.columns 
            WHERE table_schema = 'tours' 
              AND table_name = 'destinations' 
              AND column_name = 'is_featured';
        """)
        exists_tours = cursor.fetchone()
        if not exists_tours:
            print("Column 'is_featured' does not exist in 'tours.destinations'. Adding it...")
            cursor.execute("ALTER TABLE tours.destinations ADD COLUMN is_featured BOOLEAN DEFAULT FALSE;")
            cursor.execute("UPDATE tours.destinations SET is_featured = FALSE WHERE is_featured IS NULL;")
            print("Migration successful! Column 'is_featured' added to 'tours.destinations'.")
        else:
            print("Column 'is_featured' already exists in 'tours.destinations'. Skipping.")

        cursor.close()
        conn.close()
    except Exception as e:
        print(f"Error executing database migration: {e}")

if __name__ == "__main__":
    run_migration()
