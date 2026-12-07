import logging
import json
from ..config import settings

logger = logging.getLogger("stripe_integration")
logger.setLevel(logging.INFO)


def _val(obj, key, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    try:
        return getattr(obj, key, default)
    except Exception:
        try:
            return obj[key]
        except Exception:
            return default


class StripeClient:
    @staticmethod
    def _get_stripe():
        try:
            import stripe
            stripe.api_key = settings.STRIPE_SECRET_KEY
            return stripe
        except ImportError:
            logger.error("Stripe package is not installed in the environment.")
            raise RuntimeError("stripe package not installed")

    @staticmethod
    def create_payment_intent(
        amount_cents: int,
        currency: str,
        metadata: dict = None,
        idempotency_key: str = None,
        receipt_email: str = None,
        customer: str = None,
        payment_method: str = None,
        setup_future_usage: str = None,
        off_session: bool = False,
        confirm: bool = False,
    ) -> dict:
        """Create a PaymentIntent.

        - `customer` + `setup_future_usage="off_session"` on the deposit intent
          saves the card so the remaining installments can be charged later.
        - `off_session=True, confirm=True, payment_method=...` charges a saved
          card without the customer present (used by the auto-charge job).
        """
        stripe = StripeClient._get_stripe()
        params = {
            "amount": amount_cents,
            "currency": currency.lower(),
            "metadata": metadata or {},
            # Card-only, no redirect-based methods (iDEAL, etc.) — the public booking
            # flow confirms with Stripe Elements' CardElement, which never redirects,
            # so a return_url isn't available. Without this, Stripe defaults to
            # "automatic payment methods" and rejects the confirm with "must provide
            # a return_url".
            "payment_method_types": ["card"],
        }
        if receipt_email:
            params["receipt_email"] = receipt_email
        if customer:
            params["customer"] = customer
        if payment_method:
            params["payment_method"] = payment_method
        if setup_future_usage:
            params["setup_future_usage"] = setup_future_usage
        if off_session:
            params["off_session"] = True
        if confirm:
            params["confirm"] = True

        request_options = {}
        if idempotency_key:
            request_options["idempotency_key"] = idempotency_key

        try:
            logger.info("Creating Stripe Payment Intent: %s, idempotency_key: %s", params, idempotency_key)
            intent = stripe.PaymentIntent.create(**params, **request_options)
            logger.info("Stripe Payment Intent created successfully: %s (%s)",
                        _val(intent, "id"), _val(intent, "status"))
            return {
                "client_secret": _val(intent, "client_secret"),
                "payment_intent_id": _val(intent, "id"),
                "status": _val(intent, "status"),
                "amount": _val(intent, "amount"),
                "currency": _val(intent, "currency"),
                "payment_method": _val(intent, "payment_method"),
                "customer": _val(intent, "customer"),
            }
        except Exception as e:
            logger.error("Error creating Stripe Payment Intent: %s", str(e), exc_info=True)
            raise e

    @staticmethod
    def get_or_create_customer(email: str, name: str = None) -> str | None:
        """Reuse an existing Stripe Customer for this email, or create one."""
        if not email:
            return None
        stripe = StripeClient._get_stripe()
        try:
            existing = stripe.Customer.list(email=email, limit=1)
            data = _val(existing, "data") or []
            if data:
                return _val(data[0], "id")
            created = stripe.Customer.create(email=email, name=name or None)
            return _val(created, "id")
        except Exception as e:  # noqa: BLE001
            logger.error("Stripe get_or_create_customer failed for %s: %s", email, str(e))
            return None

    @staticmethod
    def retrieve_payment_intent(payment_intent_id: str) -> dict:
        stripe = StripeClient._get_stripe()
        intent = stripe.PaymentIntent.retrieve(payment_intent_id)
        return {
            "payment_intent_id": _val(intent, "id"),
            "status": _val(intent, "status"),
            "payment_method": _val(intent, "payment_method"),
            "customer": _val(intent, "customer"),
            "amount": _val(intent, "amount"),
            "amount_received": _val(intent, "amount_received"),
            "currency": _val(intent, "currency"),
        }

    @staticmethod
    def create_checkout_session(
        booking_id: str,
        amount_cents: int,
        currency: str,
        success_url: str,
        cancel_url: str,
        customer_email: str = None,
        idempotency_key: str = None,
    ) -> dict:
        stripe = StripeClient._get_stripe()
        params = {
            "payment_method_types": ["card"],
            "line_items": [
                {
                    "price_data": {
                        "currency": currency.lower(),
                        "product_data": {
                            "name": f"Booking Payment #{booking_id[:8]}",
                            "description": f"Payment for booking ID: {booking_id}",
                        },
                        "unit_amount": amount_cents,
                    },
                    "quantity": 1,
                }
            ],
            "mode": "payment",
            "success_url": success_url,
            "cancel_url": cancel_url,
            "metadata": {"booking_id": booking_id},
        }
        if customer_email:
            params["customer_email"] = customer_email

        request_options = {}
        if idempotency_key:
            request_options["idempotency_key"] = idempotency_key

        try:
            logger.info("Creating Stripe Checkout Session for booking %s", booking_id)
            session = stripe.checkout.Session.create(**params, **request_options)
            logger.info("Stripe Checkout Session created: %s", _val(session, "id"))
            return {
                "session_id": _val(session, "id"),
                "url": _val(session, "url"),
                "payment_intent_id": _val(session, "payment_intent"),
            }
        except Exception as e:
            logger.error("Error creating Stripe Checkout Session: %s", str(e), exc_info=True)
            raise e

    @staticmethod
    def construct_webhook_event(payload: bytes, sig_header: str) -> dict:
        """The Stripe event, only when its signature is valid (release readiness
        07/12, P0): an event without a configured STRIPE_WEBHOOK_SECRET, without a
        Stripe-Signature header or with a wrong signature is refused (ValueError →
        HTTP 400), never processed as raw JSON."""
        webhook_secret = settings.STRIPE_WEBHOOK_SECRET
        if not webhook_secret:
            raise ValueError("Stripe webhook secret is not configured")
        if not sig_header:
            raise ValueError("Missing Stripe-Signature header")
        stripe = StripeClient._get_stripe()
        try:
            event = stripe.Webhook.construct_event(payload, sig_header, webhook_secret)
        except Exception as e:
            logger.warning("Stripe signature verification failed: %s", str(e))
            raise ValueError("Invalid Stripe webhook signature")
        logger.info("Verified Stripe Webhook event: %s", _val(event, "type"))
        return event

    @staticmethod
    def create_refund(
        payment_intent_id: str,
        amount_cents: int = None,
        reason: str = None,
        idempotency_key: str = None,
    ) -> dict:
        stripe = StripeClient._get_stripe()
        params = {"payment_intent": payment_intent_id}
        if amount_cents is not None:
            params["amount"] = amount_cents
        if reason in ("duplicate", "fraudulent", "requested_by_customer"):
            params["reason"] = reason

        request_options = {}
        if idempotency_key:
            request_options["idempotency_key"] = idempotency_key

        try:
            logger.info("Creating Stripe refund for payment intent %s", payment_intent_id)
            refund = stripe.Refund.create(**params, **request_options)
            logger.info("Stripe refund created successfully: %s, status: %s", _val(refund, "id"), _val(refund, "status"))
            return {
                "refund_id": _val(refund, "id"),
                "status": _val(refund, "status"),
                "amount": _val(refund, "amount"),
                "currency": _val(refund, "currency"),
                "payment_intent": _val(refund, "payment_intent"),
            }
        except Exception as e:
            logger.error("Error creating Stripe refund for %s: %s", payment_intent_id, str(e), exc_info=True)
            raise e


