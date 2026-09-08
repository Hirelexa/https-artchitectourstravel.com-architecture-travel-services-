"""Aramix / Servivuelo constants — every value here is from
`wcfMotorPublicoAramix_Integracion.pdf` / ndoc.aramix.es. No invented fields."""
import enum


class FlightProvider(str, enum.Enum):
    AMADEUS = "amadeus"      # regular GDS content
    NDC = "ndc"              # currently Iberia only
    LOWCOST = "lowcost"      # Travelfusion


class FlightBookingState(str, enum.Enum):
    DRAFT = "DRAFT"
    CREATED = "CREATED"
    PRICE_CHANGED = "PRICE_CHANGED"          # W001_DIFFEMB seen, waiting for explicit accept
    MARKED_TO_TICKETING = "MARKED_TO_TICKETING"
    TICKETED = "TICKETED"
    PENDING = "PENDING"                      # LowCost LCP
    CANCELLED = "CANCELLED"
    TICKETS_CANCELLED = "TICKETS_CANCELLED"
    FAILED = "FAILED"


class TravelfusionStatus(str, enum.Enum):
    LCE = "LCE"   # Succeeded
    LCC = "LCC"   # Failed  -> restart whole flow
    LCP = "LCP"   # Pending -> DO NOT rebook; Servivuelo operators reconcile


# AirAvailRQ.IncludeNDC values
INCLUDE_NDC_NONE = "SinNDC"
INCLUDE_NDC_WITH = "ConNDC"
INCLUDE_NDC_ONLY = "SoloNDC"

# Documented error / warning codes
ERR_INVALID_CREDENTIALS = "E001_ERRCRED"    # invalid credentials / permissions
ERR_AGENCY_CARD_INVALID = "E002_TJNOVALD"   # agency payment card invalid / missing
WARN_PRICE_DIFF = "W001_DIFFEMB"            # re-pricing differs by AmountDifference

# Traveler type codes used across the app-level model
PAX_ADULT = "ADT"
PAX_CHILD = "CHD"
PAX_INFANT = "INF"

# AirTravelerInfo.TravelerType values expected by the web service
SOAP_TRAVELER_TYPE = {PAX_ADULT: "Adult", PAX_CHILD: "Child", PAX_INFANT: "Infant"}
