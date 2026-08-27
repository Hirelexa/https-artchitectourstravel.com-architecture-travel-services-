from typing import Dict, Any, Optional

OFFICIAL_PRICING_MATRIX: Dict[str, Dict[str, Any]] = {
    "spain": {
        "country_name": "Spain",
        "vat_rate": 21.0,
        "cities": ["barcelona", "madrid", "seville", "valencia", "bilbao"],
        "tiers": {
            "1-4": {"4h": 350.0, "8h": 700.0},
            "5-9": {"4h": 400.0, "8h": 800.0},
            "10-19": {"4h": 520.0, "8h": 1040.0},
            "20-29": {"4h": 650.0, "8h": 1300.0},
            "30-40": {"4h": 800.0, "8h": 1600.0},
        }
    },
    "france": {
        "country_name": "France",
        "vat_rate": 0.0,
        "cities": ["paris", "lyon", "bordeaux", "marseille"],
        "tiers": {
            "1-4": {"4h": 430.0, "8h": 860.0},
            "5-9": {"4h": 550.0, "8h": 1100.0},
            "10-19": {"4h": 730.0, "8h": 1460.0},
            "20-29": {"4h": 950.0, "8h": 1900.0},
            "30-40": {"4h": 1300.0, "8h": 2600.0},
        }
    },
    "italy": {
        "country_name": "Italy",
        "vat_rate": 0.0,
        "cities": ["milan", "rome"],
        "tiers": {
            "1-4": {"4h": 480.0, "8h": 960.0},
            "5-9": {"4h": 600.0, "8h": 1200.0},
            "10-19": {"4h": 800.0, "8h": 1600.0},
            "20-29": {"4h": 1000.0, "8h": 2000.0},
            "30-40": {"4h": 1500.0, "8h": 3000.0},
        }
    },
    "finland": {
        "country_name": "Finland",
        "vat_rate": 0.0,
        "cities": ["helsinki"],
        "tiers": {
            "1-4": {"4h": 550.0, "8h": 1100.0},
            "5-9": {"4h": 700.0, "8h": 1400.0},
            "10-19": {"4h": 950.0, "8h": 1900.0},
            "20-29": {"4h": 1200.0, "8h": 2400.0},
            "30-40": {"4h": 1700.0, "8h": 3400.0},
        }
    },
    "portugal": {
        "country_name": "Portugal",
        "vat_rate": 0.0,
        "cities": ["lisbon", "oporto", "porto"],
        "tiers": {
            "1-4": {"4h": 390.0, "8h": 780.0},
            "5-9": {"4h": 430.0, "8h": 860.0},
            "10-19": {"4h": 500.0, "8h": 1000.0},
            "20-29": {"4h": 600.0, "8h": 1200.0},
            "30-40": {"4h": 750.0, "8h": 1500.0},
        }
    },
    "usa": {
        "country_name": "USA",
        "vat_rate": 0.0,
        "cities": ["new york", "chicago"],
        "tiers": {
            "1-4": {"4h": 560.0, "8h": 1120.0},
            "5-9": {"4h": 680.0, "8h": 1360.0},
            "10-19": {"4h": 925.0, "8h": 1850.0},
            "20-29": {"4h": 1360.0, "8h": 2720.0},
            "30-40": {"4h": 1845.0, "8h": 3690.0},
        }
    },
    "singapore": {
        "country_name": "Singapore",
        "vat_rate": 0.0,
        "cities": ["singapore"],
        "tiers": {
            "1-4": {"4h": 450.0, "8h": 900.0},
            "5-9": {"4h": 650.0, "8h": 1300.0},
            "10-19": {"4h": 800.0, "8h": 1600.0},
            "20-29": {"4h": 900.0, "8h": 1800.0},
            "30-40": {"4h": 1000.0, "8h": 2000.0},
        }
    },
    "japan": {
        "country_name": "Japan",
        "vat_rate": 0.0,
        "cities": ["tokyo"],
        "tiers": {
            "1-4": {"4h": 400.0, "8h": 800.0},
            "5-9": {"4h": 470.0, "8h": 940.0},
            "10-19": {"4h": 700.0, "8h": 1400.0},
            "20-29": {"4h": 850.0, "8h": 1700.0},
            "30-40": {"4h": 1000.0, "8h": 2000.0},
        }
    },
    "morocco": {
        "country_name": "Morocco",
        "vat_rate": 0.0,
        "cities": ["casablanca"],
        "tiers": {
            "1-4": {"4h": 280.0, "8h": 560.0},
            "5-9": {"4h": 320.0, "8h": 640.0},
            "10-19": {"4h": 360.0, "8h": 720.0},
            "20-29": {"4h": 420.0, "8h": 840.0},
            "30-40": {"4h": 560.0, "8h": 1120.0},
        }
    },
    "brasil": {
        "country_name": "Brasil",
        "vat_rate": 0.0,
        "cities": ["brasilia", "brazil"],
        "tiers": {
            "1-4": {"4h": 300.0, "8h": 600.0},
            "5-9": {"4h": 350.0, "8h": 700.0},
            "10-19": {"4h": 400.0, "8h": 800.0},
            "20-29": {"4h": 550.0, "8h": 1100.0},
            "30-40": {"4h": 700.0, "8h": 1400.0},
        }
    }
}

def lookup_pricing(city: str, country: Optional[str] = None) -> Dict[str, Any]:
    norm_city = (city or "").strip().lower()
    norm_country = (country or "").strip().lower()

    for key, data in OFFICIAL_PRICING_MATRIX.items():
        if norm_country and (key in norm_country or data["country_name"].lower() in norm_country):
            return data
        if any(c in norm_city for c in data["cities"]):
            return data

    return OFFICIAL_PRICING_MATRIX["spain"]
