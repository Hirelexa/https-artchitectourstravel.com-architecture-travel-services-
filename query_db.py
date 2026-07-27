with open(r"C:\Users\91850\OneDrive\Documents\Desktop\hirelexa\ATAT_backend\backend\seed.py", "r", encoding="utf-8") as f:
    lines = f.readlines()

for i, line in enumerate(lines):
    if "SessionLocal" in line or "create_engine" in line or "Session(" in line or "sessionmaker" in line:
        print(f"Line {i+1}: {line.strip()}")
