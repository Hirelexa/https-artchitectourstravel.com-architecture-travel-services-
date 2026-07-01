import sys
import os
import subprocess
import time
import threading

def stream_logs(name, process):
    """Worker function to read stdout/stderr from subprocess and print with prefix."""
    for line in iter(process.stdout.readline, ''):
        if line:
            print(f"[{name}] {line.strip()}", flush=True)
    process.stdout.close()

def run():
    # Verify target requirements are installed
    try:
        import fastapi
        import uvicorn
        import sqlalchemy
        import celery
        import dotenv
        import reportlab
    except ImportError as e:
        print(f"Error: Missing required Python packages. {e}")
        print("Please install requirements using:")
        print("   pip install -r requirements.txt")
        sys.exit(1)

    python_exe = sys.executable

    # Ensure database exists before launching microservices
    import psycopg2
    from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
    import dotenv
    dotenv.load_dotenv()

    pg_user = os.getenv("POSTGRES_USER", "postgres")
    pg_pass = os.getenv("POSTGRES_PASSWORD", "akarsh123")
    pg_host = os.getenv("POSTGRES_HOST", "localhost")
    pg_port = os.getenv("POSTGRES_PORT", "5432")
    pg_db = os.getenv("POSTGRES_DB", "travel_os")

    try:
        conn = psycopg2.connect(
            user=pg_user,
            password=pg_pass,
            host=pg_host,
            port=pg_port,
            database="postgres"
        )
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        cur = conn.cursor()
        cur.execute(f"SELECT 1 FROM pg_database WHERE datname='{pg_db}'")
        exists = cur.fetchone()
        if not exists:
            print(f"[Launcher] Database '{pg_db}' not found. Creating database...")
            cur.execute(f"CREATE DATABASE {pg_db}")
        else:
            print(f"[Launcher] Verified database '{pg_db}' exists.")
        cur.close()
        conn.close()
    except Exception as e:
        print(f"[Launcher] Warning: Database check failed. Proceeding anyway. Detail: {e}")


    # Define startup commands
    commands = {
        "auth-service": [python_exe, "-m", "uvicorn", "backend.auth-service.app.main:app", "--port", "8001"],
        "catalogue-service": [python_exe, "-m", "uvicorn", "backend.catalogue-service.app.main:app", "--port", "8002"],
        "booking-service": [python_exe, "-m", "uvicorn", "backend.booking-service.app.main:app", "--port", "8003"],
        "crm-service": [python_exe, "-m", "uvicorn", "backend.crm-service.app.main:app", "--port", "8004"],
        "operations-service": [python_exe, "-m", "uvicorn", "backend.operations-service.app.main:app", "--port", "8005"],
        "ai-service": [python_exe, "-m", "uvicorn", "backend.ai-service.app.main:app", "--port", "8006"],
        "api-gateway": [python_exe, "-m", "uvicorn", "api-gateway.app.main:app", "--port", "8000"],
        "celery-worker": [python_exe, "-m", "celery", "-A", "backend.workers.app.celery_app.celery", "worker", "--loglevel=info", "-P", "solo"]
    }

    processes = {}
    threads = []
    print("="*60)
    print(" Starting All Travel OS Backend Services Locally...")
    print("="*60)

    # Check if Redis is online before starting Celery worker
    redis_online = False
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    try:
        import redis
        r = redis.Redis.from_url(redis_url, socket_timeout=0.2, socket_connect_timeout=0.2)
        r.ping()
        redis_online = True
    except Exception:
        pass

    try:
        for name, cmd in commands.items():
            if name == "celery-worker" and not redis_online:
                print("[Launcher] Redis is offline. Skipping celery-worker startup. (Background tasks will execute in-process/mock locally).")
                continue
            print(f"Launching {name}...")
            # Spawn service in the background
            p = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1
            )
            processes[name] = p
            
            # Start background thread to read and print service logs
            t = threading.Thread(target=stream_logs, args=(name, p), daemon=True)
            t.start()
            threads.append(t)
            
            # Brief pause to ensure DB schemas compile before next service starts
            time.sleep(1.5)

        print("\n" + "="*60)
        print(" All services started successfully!")
        print(" Press Ctrl+C to terminate all services.")
        print("="*60)
        print("API Endpoints Mapping:")
        print(" - Gateway Entrypoint: http://localhost:8000")
        print(" - Auth & RBAC API   : http://localhost:8001")
        print(" - Catalogue API     : http://localhost:8002")
        print(" - Booking API       : http://localhost:8003")
        print(" - CRM & leads API   : http://localhost:8004")
        print(" - Operations API    : http://localhost:8005")
        print(" - AI Vector API     : http://localhost:8006")
        print("="*60 + "\n")

        # Keep parent script running to monitor status
        while True:
            for name, p in list(processes.items()):
                if p.poll() is not None:
                    print(f"\n[Warning] Service '{name}' shut down unexpectedly (code: {p.returncode}).")
                    del processes[name]
            time.sleep(2)

    except KeyboardInterrupt:
        print("\n" + "="*60)
        print(" KeyboardInterrupt detected! Cleaning up all background services...")
        print("="*60)
        for name, p in processes.items():
            print(f"Stopping '{name}'...")
            p.terminate()
            
        time.sleep(1)
        
        # Force terminate if any still running
        for name, p in processes.items():
            if p.poll() is None:
                p.kill()
        print("All processes stopped successfully.")

if __name__ == "__main__":
    run()
