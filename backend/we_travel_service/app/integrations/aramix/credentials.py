"""AuthenticationCredentials { AgencyID, Password, UserID } — the mandatory first
parameter of every Aramix web method. Values come from env only; they are never
returned by any API endpoint or shipped to a frontend."""
import os

from ...config import settings
from .faults import AramixUnavailable


def is_configured() -> bool:
    return bool(
        settings.ARAMIX_ENABLED
        and (settings.ARAMIX_AGENCY_ID or os.getenv("ARAMIX_AGENCY_ID"))
        and (settings.ARAMIX_USER_ID or os.getenv("ARAMIX_USER_ID"))
        and (settings.ARAMIX_PASSWORD or os.getenv("ARAMIX_PASSWORD"))
    )


def build_credentials() -> dict:
    agency = settings.ARAMIX_AGENCY_ID or os.getenv("ARAMIX_AGENCY_ID")
    user = settings.ARAMIX_USER_ID or os.getenv("ARAMIX_USER_ID")
    password = settings.ARAMIX_PASSWORD or os.getenv("ARAMIX_PASSWORD")
    if not (agency and user and password):
        raise AramixUnavailable(
            "Aramix credentials missing — set ARAMIX_AGENCY_ID / ARAMIX_USER_ID / "
            "ARAMIX_PASSWORD in .env (TEST credentials from Servivuelo)."
        )
    return {"AgencyID": agency, "UserID": user, "Password": password}
