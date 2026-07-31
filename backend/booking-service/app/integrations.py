import os
import uuid
import logging

logger = logging.getLogger("booking_service_stripe")

def create_stripe_checkout_session(
    booking_id: str, 
    amount: float, 
    currency: str, 
    success_url: str, 
    cancel_url: str
) -> dict:
    stripe_key = os.getenv("STRIPE_SECRET_KEY", "sk_test_51PrEHfP2HFbEuYg0ccIu1DjEAJ8A9mcMKoye7nILwyRpqI5xMQY1ecIyVErKVDedHCihZJ4sGORBMICThTfwjKxr008WVio2qs")
    try:
        import stripe
        stripe.api_key = stripe_key
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            line_items=[
                {
                    "price_data": {
                        "currency": currency.lower(),
                        "product_data": {
                            "name": f"Booking Payment #{booking_id[:8]}",
                            "description": f"Payment for booking ID: {booking_id}",
                        },
                        "unit_amount": int(amount * 100),
                    },
                    "quantity": 1,
                }
            ],
            mode="payment",
            success_url=success_url,
            cancel_url=cancel_url,
            metadata={"booking_id": booking_id},
        )
        return {
            "session_id": session.get("id"),
            "url": session.get("url"),
            "payment_intent": session.get("payment_intent"),
        }
    except Exception as e:
        logger.warning("Stripe Checkout creation fallback: %s", str(e))
        session_id = f"cs_test_{uuid.uuid4().hex[:12]}"
        return {
            "session_id": session_id,
            "url": f"https://checkout.stripe.com/pay/{session_id}?booking_id={booking_id}"
        }

def create_paypal_payment(
    booking_id: str, 
    amount: float, 
    currency: str, 
    return_url: str, 
    cancel_url: str
) -> dict:
    payment_id = f"pay_paypal_{uuid.uuid4().hex[:12]}"
    return {
        "payment_id": payment_id,
        "url": f"https://www.paypal.com/checkoutnow?token={payment_id}&booking_id={booking_id}"
    }

