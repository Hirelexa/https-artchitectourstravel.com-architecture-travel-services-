"""Thin SOAP/WCF client for the Aramix `ServiceAereo` web service (verified against
the live TEST WSDL:  http://integrawspublico.aramix.es/v1_0/ServiceAereo.svc?singleWsdl).

Every operation takes `credentials` first, then its request part. We pass parts
positionally so the exact WCF part name per operation does not matter. Each call
checks `response.Error` before returning the raw zeep object; mapping SOAP <->
clean dict happens only in `mappers.py`.

The zeep client is built lazily and cached — importing this module never touches
the network, so the app boots even when Aramix is unreachable/unconfigured.
"""
import logging
import os
import threading

from ...config import settings
from .credentials import build_credentials, is_configured
from .faults import AramixError, AramixUnavailable, raise_for_error

logger = logging.getLogger(__name__)

_zeep_client = None
_lock = threading.Lock()


def _build_zeep_client():
    try:
        from zeep import Client, Settings as ZeepSettings
        from zeep.transports import Transport
        from zeep.cache import InMemoryCache
        from requests import Session
    except ImportError as exc:  # pragma: no cover
        raise AramixUnavailable(f"zeep not installed: {exc}")

    session = Session()
    transport = Transport(
        session=session,
        cache=InMemoryCache(),
        timeout=settings.ARAMIX_TIMEOUT_SECONDS,
        operation_timeout=settings.ARAMIX_TIMEOUT_SECONDS,
    )
    zsettings = ZeepSettings(strict=False, xml_huge_tree=True)
    local_wsdl = os.path.join(os.path.dirname(__file__), "ServiceAereo.wsdl")
    wsdl_source = local_wsdl if os.path.exists(local_wsdl) else (settings.ARAMIX_WSDL_URL or "https://wspublico.aramix.es/v1_0/ServiceAereo.svc?singleWsdl")
    try:
        client = Client(wsdl_source, transport=transport, settings=zsettings)
    except Exception as exc:
        fallback_url = "https://wspublico.aramix.es/v1_0/ServiceAereo.svc?singleWsdl"
        try:
            client = Client(fallback_url, transport=transport, settings=zsettings)
        except Exception:
            raise AramixUnavailable(f"could not load Aramix WSDL ({wsdl_source}): {exc}")

    try:
        client.service._binding_options["address"] = settings.ARAMIX_SERVICE_URL
    except Exception:  # pragma: no cover
        pass
    return client


def get_zeep():
    global _zeep_client
    if not is_configured():
        raise AramixUnavailable("Aramix is disabled or not configured (see ARAMIX_* env vars).")
    if _zeep_client is None:
        with _lock:
            if _zeep_client is None:
                logger.info("Building Aramix zeep client (env=%s)", settings.ARAMIX_ENV)
                _zeep_client = _build_zeep_client()
    return _zeep_client


def reset_client():
    global _zeep_client
    with _lock:
        _zeep_client = None


def get_type(qname: str):
    """Expose a WSDL type factory (e.g. 'ns0:ArrayOfInt') to the mappers."""
    return get_zeep().get_type(qname)


class AramixClient:
    def _call(self, operation: str, *parts):
        svc_fn = getattr(get_zeep().service, operation, None)
        if svc_fn is None:
            raise AramixError("NO_OPERATION", f"WSDL exposes no operation '{operation}'")
        creds = build_credentials()

        if settings.ARAMIX_SOAP_LOG:
            logger.info("Aramix -> %s", operation)

        def _invoke():
            return svc_fn(creds, *parts)

        try:
            response = _invoke()
        except (AramixError, AramixUnavailable):
            raise
        except Exception as exc:  # transport / socket -> one retry
            logger.warning("Aramix %s transport error (%s); retrying once", operation, exc)
            try:
                response = _invoke()
            except Exception as exc2:
                raise AramixUnavailable(f"{operation} transport failure: {exc2}")

        raise_for_error(response)
        return response

    # ── search ───────────────────────────────────────────────────────────
    def air_avail_search(self, avail_rq: dict):          return self._call("AirAvailSearch", avail_rq)
    def air_avail_calendar_search(self, avail_rq: dict): return self._call("AirAvailCalendarSearch", avail_rq)
    def air_avail_multi_segment_search(self, rq: dict):  return self._call("AirAvailMultiSegmentSearch", rq)
    def air_avail_get_rate_notes(self, rq: dict):        return self._call("AirAvailGetRateNotes", rq)
    def air_avail_get_fare_families(self, rq: dict):     return self._call("AirAvailGetFareFamilies", rq)
    def air_destination_airports_list(self):             return self._call("AirDestinationAirportsList")
    def air_municipal_code_list(self):                   return self._call("AirMunicipalCodeList")
    def airline_carriers_list(self):                     return self._call("AirlineCarriersList")

    # ── Amadeus booking lifecycle ───────────────────────────────────────
    def air_booking_create(self, air_booking_rq: dict): return self._call("AirBookingCreate", air_booking_rq)
    def air_booking_edit(self, booking_id: int):        return self._call("AirBookingEdit", int(booking_id))
    def air_booking_mark_to_ticketing(self, rq: dict):  return self._call("AirBookingMarkToTicketing", rq)
    def air_booking_ticketing(self, rq: dict):          return self._call("AirBookingTicketing", rq)
    def air_booking_cancel(self, booking_id: int):      return self._call("AirBookingCancel", int(booking_id))
    def air_booking_cancel_tickets(self, booking_id: int):
        return self._call("AirBookingCancelTickets", int(booking_id))
    def air_booking_update_price(self, rq: dict):       return self._call("AirBookingUpdatePrice", rq)
    def air_booking_search(self, rq: dict):             return self._call("AirBookingSearch", rq)

    # ── NDC ────────────────────────────────────────────────────────────
    def air_booking_precheck_ndc(self, rq: dict):       return self._call("AirBookingPreCheckNDC", rq)

    # ── LowCost (Travelfusion) ────────────────────────────────────────
    def air_booking_precheck_lowcost_tf(self, rq: dict):  return self._call("AirBookingPreCheckLowCostTf", rq)
    def air_booking_check_fee_lowcost_tf(self, rq: dict): return self._call("AirBookingCheckFeeLowCostTf", rq)
    def air_booking_ticketing_lowcost_tf(self, rq: dict): return self._call("AirBookingTicketingLowCostTf", rq)


client = AramixClient()
