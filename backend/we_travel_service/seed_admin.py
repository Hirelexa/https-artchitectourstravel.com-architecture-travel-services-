"""One-off script: create/update the fixed admin login used by the frontend.

Usage (from this directory, with the project venv active):
    python seed_admin.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.db_config import SessionLocal, Base, engine
from app.models import User, UserRole
from app.utils.security import hash_password

ADMIN_EMAIL = "admin@hirelexa.com"
ADMIN_PASSWORD = "admin@123"


def run():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == ADMIN_EMAIL).first()
        if user:
            user.hashed_password = hash_password(ADMIN_PASSWORD)
            user.role = UserRole.ADMIN
            user.is_active = True
            user.full_name = user.full_name or "Admin"
            print(f"Updated existing admin user {ADMIN_EMAIL}")
        else:
            user = User(
                email=ADMIN_EMAIL,
                hashed_password=hash_password(ADMIN_PASSWORD),
                full_name="Admin",
                role=UserRole.ADMIN,
                is_active=True,
            )
            db.add(user)
            print(f"Created admin user {ADMIN_EMAIL}")
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    run()
