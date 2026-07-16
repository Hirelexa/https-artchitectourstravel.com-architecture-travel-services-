import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

def create_database():
    try:
        # Connect to the default 'postgres' database
        conn = psycopg2.connect(
            dbname="postgres",
            user="postgres",
            password="akarsh123",
            host="localhost",
            port="5432"
        )
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        cursor = conn.cursor()

        # Check if the database exists
        cursor.execute("SELECT 1 FROM pg_catalog.pg_database WHERE datname = 'artchitectours';")
        exists = cursor.fetchone()
        
        if not exists:
            print("Database 'artchitectours' does not exist. Creating...")
            cursor.execute("CREATE DATABASE artchitectours;")
            print("Database 'artchitectours' created successfully.")
        else:
            print("Database 'artchitectours' already exists.")
            
        cursor.close()
        conn.close()
    except Exception as e:
        print("Error checking/creating database:", e)

if __name__ == "__main__":
    create_database()
