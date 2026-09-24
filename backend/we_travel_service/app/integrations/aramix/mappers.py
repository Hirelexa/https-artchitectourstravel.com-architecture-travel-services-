"""The ONLY module that understands Aramix SOAP shapes. Field names below are
verified against the live TEST WSDL (namespace http://webservices.aramix.es).

Above this module everything is plain dicts.
"""
from datetime import date, datetime

from .constants import INCLUDE_NDC_NONE, PAX_ADULT, PAX_CHILD, PAX_INFANT

# AirTravelerTypes / AirAvailIncludeNDC / AirPaymentForms / AirTravelerTitles /
# AirTravelerDocumentTypes enum values (from the WSDL simpleType restrictions).
SOAP_TRAVELER_TYPE = {PAX_ADULT: "Adult", PAX_CHILD: "Child", PAX_INFANT: "Infant"}
SOAP_TITLE = {"MR": "Mr", "MRS": "Mrs", "MS": "Ms"}
SOAP_DOC_TYPE = {"DNI": "DNI", "NIE": "NIE", "PAS": "PAS", "PASSPORT": "PAS"}
PAYMENT_SALDO = "SAL"


# ── generic helpers ─────────────────────────────────────────────────────
def _a(obj, *names, default=None):
    for n in names:
        v = getattr(obj, n, None)
        if v is not None:
            return v
    return default


def _num(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _iso(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def _ddmmyyyy(v):
    """Aramix AirFlightSegmentRQ.DepartureDate wants dd/MM/yyyy (not ISO)."""
    if v is None:
        return v
    if isinstance(v, (datetime, date)):
        return v.strftime("%d/%m/%Y")
    s = str(v).strip()
    # ISO 'yyyy-MM-dd' (optionally with time) -> dd/MM/yyyy
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    return s  # already dd/MM/yyyy (or some other caller-supplied form)


def _list(v):
    """Return a plain list. This WCF service wraps every collection in an
    `ArrayOf<Type>` object whose single child holds the real list
    (e.g. AirPricingGroups.AirPricingGroup), so unwrap that first."""
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return list(v)
    values = getattr(v, "__values__", None)
    if isinstance(values, dict) and len(values) == 1:
        inner = next(iter(values.values()))
        if inner is None:
            return []
        return list(inner) if isinstance(inner, (list, tuple)) else [inner]
    return [v]


# ── request builders ───────────────────────────────────────────────────
def build_avail_rq(segments: list[dict], pax: dict, include_lowcost: bool,
                   include_ndc: str = INCLUDE_NDC_NONE, direct_only: bool = False) -> dict:
    """-> AirAvailRQ.  segments: [{origin, destination, departure_date}].

    `pax` keys: adults / children / infants (anything the caller labels "youth"
    must already be folded into `adults`). NOTE: the availability call never
    sends a resident flag — Aramix rejects `IsResident=true` outside resident
    O&Ds ("ERROR CRITERIOS"). Residence is declared later, at AirBookingCreate,
    and SARA-verified at ticketing, so *_residents counts are ignored here."""
    def _n(k):
        return max(0, int(pax.get(k, 0) or 0))

    travelers = []
    for kind, cnt_key in (("Adult", "adults"), ("Child", "children"), ("Infant", "infants")):
        total = max(1, _n(cnt_key)) if cnt_key == "adults" else _n(cnt_key)
        for _ in range(total):
            travelers.append({"TravelerType": kind, "IsResident": False})

    flight_segments = []
    for s in segments:
        dep = s["departure_date"]
        flight_segments.append({
            "DepartureAirportLocationCode": s["origin"],
            "ArrivalAirportLocationCode": s["destination"],
            "DepartureDate": _ddmmyyyy(dep),
            "DepartureIsCity": False,
            "ArrivalIsCity": False,
        })

    return {
        "DirectFlightsOnly": bool(direct_only),
        "IncludeLowCost": bool(include_lowcost),
        "IncludeNDC": include_ndc or INCLUDE_NDC_NONE,
        "OnlyFaresWithBaggage": False,
        "Travelers": {"AirTravelerInfo": travelers},
        "FlightSegments": {"AirFlightSegmentRQ": flight_segments},
    }


def build_air_booking_rq(offer: dict, travelers: list[dict], *, payment_form: str,
                         precheck_ndc_id=None, luggage_request_id=None,
                         fare_families_request_id=None, fare_families_description=None,
                         amount_difference_accepted=None, residents: bool = False) -> dict:
    """-> AirBookingRQ (also used as the input to AirBookingCheckFeeLowCostTf)."""
    rq = {
        "AvailRequestID": offer.get("request_id"),
        "PricingGroupID": offer.get("pricing_group_id"),
        "ItinerariesID": {"int": [int(i) for i in (offer.get("itinerary_ids") or []) if i is not None]},
        "AirTravelers": {"AirTraveler": [_traveler_to_soap(t, i, residents=residents)
                                         for i, t in enumerate(travelers, start=1)]},
        "EmisionSaldo": (str(payment_form).upper() == PAYMENT_SALDO),
    }
    if amount_difference_accepted is not None:
        rq["AmountDifference"] = amount_difference_accepted
        rq["AmountDifferenceAccepted"] = amount_difference_accepted
    if precheck_ndc_id:
        rq["PreCheckNDCID"] = precheck_ndc_id
    if luggage_request_id:
        rq["LuggageRequestID"] = luggage_request_id
    if fare_families_request_id:
        rq["FareFamiliesBooking"] = True
        rq["FareFamiliesRequestID"] = fare_families_request_id
        rq["FareFamiliesDescription"] = {"string": fare_families_description or []}
    return rq


def build_mark_to_ticketing_rq(booking_id, payment_form: str,
                               amount_difference=None) -> dict:
    rq = {"BookingID": int(booking_id), "PaymentForm": (payment_form or PAYMENT_SALDO)}
    if amount_difference is not None:
        rq["AmountDifference"] = amount_difference
    return rq


def _traveler_to_soap(t: dict, seq: int, *, residents: bool) -> dict:
    code = (t.get("type") or PAX_ADULT).upper()
    title = SOAP_TITLE.get((t.get("title") or "").upper().rstrip("."))
    doc_type = SOAP_DOC_TYPE.get((t.get("document_type") or "").upper())
    soap = {
        "TravelerType": SOAP_TRAVELER_TYPE.get(code, "Adult"),
        "TravelerID": t.get("traveler_id") or seq,
        "FirstName": t.get("first_name"),
        "LastName": t.get("last_name"),
        "DocumentNumber": t.get("document_number"),
        "Email": t.get("email"),
        "Phone": t.get("phone"),
        "BirthDate": t.get("birth_date"),
    }
    if title:
        soap["TravelerTitle"] = title
    if doc_type:
        soap["DocumentType"] = doc_type
    if residents and t.get("is_resident"):
        soap.update({
            "IsResident": True,
            "IsResidentValidate": True,
            "ResidentCityCode": t.get("resident_city_code"),
        })
    return {k: v for k, v in soap.items() if v is not None}


# ── response mappers ───────────────────────────────────────────────────
def avail_rs_to_offers(rs) -> list[dict]:
    """AirAvailRS -> flat offer dicts, one per AirPricingGroupOption."""
    request_id = _a(rs, "RequestID")
    avail = _a(rs, "AirAvail")
    if avail is None:
        return []

    itineraries = {}
    for it in _list(_a(avail, "AirItineraries")):
        key = _a(it, "ItineraryID")
        if key is not None:
            itineraries[key] = it
    is_resident_dest = bool(_a(avail, "IsResidentDestination", default=False))

    offers = []
    for pg in _list(_a(avail, "AirPricingGroups")):
        pg_id = _a(pg, "PricingGroupID")
        total = _num(_a(pg, "TotalAmount"))
        deadline = _a(pg, "LastTicketDate")
        is_lowcost = bool(_a(pg, "IsLowCost", default=False))
        taxes = {
            "adult": _num(_a(pg, "AdultTaxAmount")),
            "child": _num(_a(pg, "ChildrenTaxAmount")),
            "infant": _num(_a(pg, "InfantTaxAmount")),
            "agency_fee": _num(_a(pg, "AgencyFeeAmount")),
            "aramix_fee": _num(_a(pg, "AramixFeeAmount")),
            "discount": _num(_a(pg, "DiscountAmount")),
        }
        per_pax = {
            "adult": _num(_a(pg, "AdultTicketAmount")),
            "child": _num(_a(pg, "ChildrenTicketAmount")),
            "infant": _num(_a(pg, "InfantTicketAmount")),
        }
        for opt in _list(_a(pg, "AirPricingGroupOptions")):
            priced = _list(_a(opt, "AirPricedItineraries"))
            itin_ids = [_a(p, "ItineraryID") for p in priced]
            is_ndc = bool(_a(opt, "IsNDCx", default=False))
            provider = "ndc" if is_ndc else ("lowcost" if is_lowcost else "amadeus")
            offers.append({
                "request_id": request_id,
                "pricing_group_id": pg_id,
                "pricing_group_option_id": _a(opt, "PricingGroupOptionID"),
                "itinerary_ids": [i for i in itin_ids if i is not None],
                "marketing_carrier": _a(opt, "MarketingCarrierCode"),
                "airline_logo_url": _a(opt, "AirlineLogoUrl"),
                "fare_type": _first_leg_attr(priced, "FareType"),
                "provider": provider,
                "is_fare_families": bool(_a(opt, "IsFareFamilies", default=False)),
                "is_resident_destination": is_resident_dest,
                "mandatory_tsa": bool(_a(opt, "MandatoryTSAData", default=False)),
                "transit_usa": bool(_a(opt, "TransitUSA", default=False)),
                "total_amount": total,
                "total_agency_amount": None,       # only present on the booking RS
                "per_pax_amount": per_pax,
                "currency": "EUR",                 # AirAvailRS carries no currency; Servivuelo is EUR
                "taxes": taxes,
                "baggage": _baggage_from(priced),
                "available_seats": _num(_first_leg_attr(priced, "AvailableSeats")),
                "segments": _segments_from(priced, itineraries),
                "ticket_issue_date_limit": _iso(deadline),
            })
    return offers


def booking_rs_to_dict(rs) -> dict:
    """AirBookingRS -> {booking fields, travelers[], segments[], amount_difference}."""
    b = _a(rs, "AirBooking")
    out = {
        "request_id": _a(rs, "RequestID"),
        "amount_difference": _num(_a(rs, "AmountDifference")),
    }
    if b is None:
        out.update({"travelers": [], "segments": []})
        return out

    tickets_by_pax = {}
    for tk in _list(_a(b, "FlightTickets")):
        pax_id = _a(tk, "TravelerID")
        if pax_id is not None:
            tickets_by_pax.setdefault(pax_id, _a(tk, "TicketNumber"))

    out.update({
        "aramix_booking_id": _a(b, "BookingID"),
        "booking_reference": _a(b, "BookingReference", "AirlineBookingReference", "AlternativeBookingReference"),
        "amount_total": _num(_a(b, "TotalAmount")),
        "amount_agency": _num(_a(b, "TotalAgencyAmount")),
        "currency": "EUR",
        "amount_difference": _num(_a(b, "AmountDifference")) or out["amount_difference"],
        "ticket_issue_date_limit": _iso(_a(b, "TicketIssueDateLimit")),
        "booking_status": _a(b, "BookingStatus"),
        "luggage_request_id": _a(b, "LuggageRequestID"),
        "precheck_ndc_id": _a(b, "PreCheckNDCIdPeticion"),
        "travelers": _booking_travelers_from(b, tickets_by_pax),
        "segments": _booking_segments_from(b),
        "has_tickets": bool(_list(_a(b, "FlightTickets"))),
    })
    return out


def airports_rs_to_list(rs) -> list[dict]:
    """AirDestinationAirportsList -> [{iata, city_code, name, country, is_city, is_train_or_bus}]."""
    out = []
    for a in _list(rs):
        iata = _a(a, "AirportLocationCode", "IATA", "Code")
        if not iata:
            continue
        out.append({
            "iata": iata,
            "city_code": _a(a, "CityLocationCode"),
            "name": _a(a, "Description", "Name"),
            "country": _a(a, "Country", "CountryCode"),
            "is_city": bool(_a(a, "IsCity", default=False)),
            "is_train_or_bus": bool(_a(a, "IsTrainOrBus", default=False)),
        })
    return out


# ── sub-mappers ───────────────────────────────────────────────────────
def _baggage_from(priced):
    out = []
    for p in priced:
        for leg in _list(_a(p, "AirPricedItineraryLegs")):
            qty = _a(leg, "QuantityBaggageADT")
            weight = _a(leg, "QuantityWeightADT")
            unit = _a(leg, "MeasureUnitADT")
            qtype = _a(leg, "QuantityTypeADT")
            has_pieces = qty not in (None, "", "0", 0)
            has_weight = _num(weight) not in (None, 0.0)
            if has_pieces:
                label = "bag" if str(qtype).upper() in ("", "N", "P", "PC") else str(qtype)
                summary = f"{qty} checked {label}".strip()
            elif has_weight:
                summary = f"{_num(weight):g} {unit or 'kg'}".strip()
            else:
                summary = "Cabin bag only / see fare rules"
            out.append({"pieces": qty, "weight": _num(weight), "unit": unit, "summary": summary})
    return out


def _segments_from(priced, itineraries):
    out = []
    for p in priced:
        it = itineraries.get(_a(p, "ItineraryID"))
        if it is None:
            continue
        legs = _itinerary_legs_from(it)
        first_leg = legs[0] if legs else {}
        last_leg = legs[-1] if legs else {}
        out.append({
            "segment_number": _a(it, "SegmentNumber"),
            "origin": _a(it, "DepartureAirportLocationCode") or first_leg.get("origin"),
            "destination": _a(it, "ArrivalAirportLocationCode") or last_leg.get("destination"),
            "departure_dt": _iso(_a(it, "DepartureDateTime")) or first_leg.get("departure_dt"),
            "arrival_dt": _iso(_a(it, "ArrivalDateTime")) or last_leg.get("arrival_dt"),
            "duration": _a(it, "TotalDuration"),
            "stops": max(0, len(legs) - 1),
            "marketing_carrier": first_leg.get("marketing_carrier"),
            "operating_carrier": first_leg.get("operating_carrier"),
            "flight_number": first_leg.get("flight_number"),
            "cabin_class": _first_leg_attr([p], "CabinClass"),
            "cabin_type": _first_leg_attr([p], "CabinType"),
            "fare_code": _first_leg_attr([p], "FareCode"),
            "available_seats": _num(_first_leg_attr([p], "AvailableSeats")),
            "legs": legs,
        })
    return out


def _itinerary_legs_from(it):
    out = []
    for leg in _list(_a(it, "AirItineraryLegs")):
        out.append({
            "marketing_carrier": _a(leg, "MarketingAirlineCode", "MarketingCarrierCode", "MarketingCarrier"),
            "operating_carrier": _a(leg, "OperatingAirlineCode", "OperatingCarrierCode"),
            "flight_number": _a(leg, "FlightNumber"),
            "origin": _a(leg, "DepartureAirportLocationCode", "Origin"),
            "destination": _a(leg, "ArrivalAirportLocationCode", "Destination"),
            "departure_dt": _iso(_a(leg, "DepartureDateTime")),
            "arrival_dt": _iso(_a(leg, "ArrivalDateTime")),
        })
    return out


def _first_leg_attr(priced_list, name):
    for p in priced_list:
        for leg in _list(_a(p, "AirPricedItineraryLegs")):
            v = getattr(leg, name, None)
            if v is not None:
                return v
    return None


def _booking_travelers_from(b, tickets_by_pax):
    out = []
    for t in _list(_a(b, "AirTravelers")):
        pax_id = _a(t, "TravelerID")
        out.append({
            "traveler_id": pax_id,
            "type": _a(t, "TravelerType"),
            "title": _a(t, "TravelerTitle"),
            "first_name": _a(t, "FirstName"),
            "last_name": _a(t, "LastName"),
            "document_type": _a(t, "DocumentType"),
            "document_number": _a(t, "DocumentNumber"),
            "birth_date": _a(t, "BirthDate"),
            "email": _a(t, "Email"),
            "phone": _a(t, "Phone"),
            "ticket_number": tickets_by_pax.get(pax_id),
            "ticket_amount": _num(_a(t, "TicketAmount")),
            "tax_amount": _num(_a(t, "TaxAmount")),
            "fee_amount": _num(_a(t, "AgencyFeeAmount")),
        })
    return out


def _booking_segments_from(b):
    out = []
    for s in _list(_a(b, "AirBookingFlightSegments")):
        out.append({
            "segment_number": _a(s, "SegmentNumber"),
            "origin": _a(s, "DepartureAirportLocationCode"),
            "destination": _a(s, "ArrivalAirportLocationCode"),
            "departure_dt": _iso(_a(s, "DepartureDateTime")),
            "arrival_dt": _iso(_a(s, "ArrivalDateTime")),
            "marketing_carrier": _a(b, "MarketingCarrierCode"),
            "operating_carrier": None,
            "flight_number": None,
            "cabin_class": None,
            "cabin_type": None,
            "fare_code": None,
            "legs": _booking_segment_legs_from(s),
        })
    return out


def _booking_segment_legs_from(s):
    out = []
    for leg in _list(_a(s, "FlightSegmentLegs")):
        out.append({
            "marketing_carrier": _a(leg, "MarketingAirlineCode", "MarketingCarrierCode"),
            "operating_carrier": _a(leg, "OperatingAirlineCode", "OperatingCarrierCode"),
            "flight_number": _a(leg, "FlightNumber"),
            "origin": _a(leg, "DepartureAirportLocationCode"),
            "destination": _a(leg, "ArrivalAirportLocationCode"),
            "departure_dt": _iso(_a(leg, "DepartureDateTime")),
            "arrival_dt": _iso(_a(leg, "ArrivalDateTime")),
        })
    return out
