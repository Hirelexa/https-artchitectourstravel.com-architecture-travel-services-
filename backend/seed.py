import sys
import os
import importlib

# Add root directory to sys.path to allow importing hyphenated packages
sys.path.insert(0, os.getcwd())

import dotenv
dotenv.load_dotenv()

def run_seeding():
    print("Starting database seeding...")
    
    try:
        # Import central database
        db_module = importlib.import_module("backend.database")
        models_module = importlib.import_module("backend.auth-service.app.models")
        security_module = importlib.import_module("backend.auth-service.app.security")
        crud_module = importlib.import_module("backend.auth-service.app.crud")
        
        SessionLocal = db_module.SessionLocal
        User = models_module.User
        Role = models_module.Role
        
        db = SessionLocal()
        
        # 1. Ensure schemas and roles exist by running the base auth seed first
        print("Ensuring roles and permissions are initialized...")
        db_module.init_db()
        crud_module.seed_roles_and_permissions(db)
        
        # 2. Seed the 4 test users (admin, customer, guide, supplier)
        test_users = [
            {"email": "admin@travelos.com", "first_name": "Admin", "last_name": "User", "role": "admin"},
            {"email": "customer@travelos.com", "first_name": "Customer", "last_name": "User", "role": "customer"},
            {"email": "guide@travelos.com", "first_name": "Guide", "last_name": "User", "role": "guide"},
            {"email": "supplier@travelos.com", "first_name": "Supplier", "last_name": "User", "role": "supplier"},
        ]
        
        print("Checking/creating user accounts...")
        for u_data in test_users:
            db_user = db.query(User).filter(User.email == u_data["email"]).first()
            if not db_user:
                hashed_pass = security_module.get_password_hash("SecurePassword123")
                db_user = User(
                    email=u_data["email"],
                    hashed_password=hashed_pass,
                    first_name=u_data["first_name"],
                    last_name=u_data["last_name"],
                    is_active=True,
                    is_verified=True
                )
                db.add(db_user)
                db.commit()
                db.refresh(db_user)
                print(f"Created user: {u_data['email']}")
                
                # Fetch role and link
                role = db.query(Role).filter(Role.name == u_data["role"]).first()
                if role:
                    db_user.roles.append(role)
                    db.commit()
                    print(f"  Assigned role '{u_data['role']}' to {u_data['email']}")
            else:
                print(f"User {u_data['email']} already exists. Skipping.")
                
        db.close()
        print("Seeding completed successfully!")
        
    except Exception as e:
        print("An error occurred during seeding:", e)

if __name__ == "__main__":
    run_seeding()
