import os
import uuid

def create_stripe_checkout_session(
    booking_id: str, 
    amount: float, 
    currency: str, 
    success_url: str, 
    cancel_url: str
) -> dict:
    session_id = f"cs_test_{uuid.uuid4().hex[:12]}"
    # Return mock session ID and payment redirect page URL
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
