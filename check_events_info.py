import urllib.request
import json

try:
    print("Requesting events-info for ENG...")
    with urllib.request.urlopen("http://localhost:8000/tours/api/events-info?lang=ENG") as response:
        data = json.loads(response.read().decode())
        print("Categories count:", len(data.get("categories", [])))
        print("Offers count:", len(data.get("offer", [])))
        print("Process steps count:", len(data.get("process", [])))
        for s in data.get("process", []):
            print(f"- Step {s.get('step')}: {s.get('title')}")
except Exception as e:
    print("Error:", e)
