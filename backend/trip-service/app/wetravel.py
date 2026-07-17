import os
import requests
import logging
from typing import Optional

logger = logging.getLogger(__name__)

WETRAVEL_API_KEY = os.getenv("WETRAVEL_API_KEY")
WETRAVEL_API_URL = "https://api.wetravel.com/v1"

def get_access_token() -> Optional[str]:
    if not WETRAVEL_API_KEY:
        logger.warning("WETRAVEL_API_KEY is not set. Skipping WeTravel integration.")
        return None
    return WETRAVEL_API_KEY

def create_draft_trip(trip_data: dict) -> Optional[str]:
    """
    Creates a draft trip in WeTravel and returns the trip_uuid.
    trip_data should be a dictionary containing at least 'title' and 'start_date'.
    """
    token = get_access_token()
    if not token:
        return None

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    payload = {
        "title": trip_data.get("title", "New Trip"),
        "start_date": trip_data.get("start_date", "2025-01-01"), # Fallback
    }
    
    try:
        response = requests.post(f"{WETRAVEL_API_URL}/draft_trips", json=payload, headers=headers)
        response.raise_for_status()
        
        data = response.json()
        return data.get("trip_uuid")
    except requests.exceptions.RequestException as e:
        logger.error(f"Failed to create draft trip on WeTravel: {e}")
        if e.response is not None:
            logger.error(f"WeTravel Response: {e.response.text}")
        return None
