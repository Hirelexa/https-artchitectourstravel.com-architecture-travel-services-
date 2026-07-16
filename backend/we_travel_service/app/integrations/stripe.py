from ..config import settings


class StripeClient:
    @staticmethod
    def _get_stripe():
        try:
            import stripe
            stripe.api_key = settings.STRIPE_SECRET_KEY
            return stripe
        except ImportError:
            raise RuntimeError("stripe package not installed")

    @staticmethod
    def create_payment_intent(amount_cents: int, currency: str, metadata: dict = None) -> dict:
        stripe = StripeClient._get_stripe()
        intent = stripe.PaymentIntent.create(
            amount=amount_cents,
            currency=currency,
            metadata=metadata or {},
        )
        return {"client_secret": intent["client_secret"], "payment_intent_id": intent["id"]}

    @staticmethod
    def construct_webhook_event(payload: bytes, sig_header: str) -> dict:
        stripe = StripeClient._get_stripe()
        return stripe.Webhook.construct_event(payload, sig_header, settings.STRIPE_WEBHOOK_SECRET)

    @staticmethod
    def create_refund(payment_intent_id: str, amount_cents: int) -> dict:
        stripe = StripeClient._get_stripe()
        refund = stripe.Refund.create(payment_intent=payment_intent_id, amount=amount_cents)
        return {"refund_id": refund["id"], "status": refund["status"]}
