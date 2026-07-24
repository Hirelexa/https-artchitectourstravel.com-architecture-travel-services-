from .app.db_config import SessionLocal
from .app.models import User, UserRole
from .app.utils.security import hash_password

ADMIN_EMAIL = "admin@artchitectourstravel.com"
ADMIN_PASSWORD = "Admin@123"


def seed_db():
    db = SessionLocal()
    try:
        existing = db.query(User).filter(User.email == ADMIN_EMAIL).first()
        if existing:
            print(f"We Travel admin user already exists: {ADMIN_EMAIL}")
            return
        admin = User(
            email=ADMIN_EMAIL,
            hashed_password=hash_password(ADMIN_PASSWORD),
            full_name="Admin",
            role=UserRole.ADMIN,
            is_active=True,
        )
        db.add(admin)
        db.commit()
        print(f"Seeded We Travel admin user: {ADMIN_EMAIL}")
    finally:
        db.close()
