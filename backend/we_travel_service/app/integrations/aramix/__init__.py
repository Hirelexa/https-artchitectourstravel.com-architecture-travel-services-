"""Aramix / Servivuelo SOAP flight engine integration.

Importing this package never touches the network — the zeep client is built
lazily on first use (see `client.get_zeep`)."""
from .client import client, AramixClient, get_zeep, reset_client  # noqa: F401
from .credentials import is_configured  # noqa: F401
from .faults import (  # noqa: F401
    AramixError, AramixUnavailable, AramixWarning,
    collect_warnings, price_diff_warning, raise_for_error,
)
from .constants import (  # noqa: F401
    FlightProvider, FlightBookingState, TravelfusionStatus,
    INCLUDE_NDC_NONE, INCLUDE_NDC_WITH, INCLUDE_NDC_ONLY,
    WARN_PRICE_DIFF, ERR_INVALID_CREDENTIALS, ERR_AGENCY_CARD_INVALID,
    PAX_ADULT, PAX_CHILD, PAX_INFANT,
)
from . import mappers  # noqa: F401
