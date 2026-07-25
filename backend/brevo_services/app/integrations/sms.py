from datetime import datetime, timezone

from ..config import settings


class SmsClient:
    """Twilio SMS send when TWILIO_* env vars are configured; otherwise falls
    back to a local mock log (mirrors the pattern already used elsewhere in
    this backend for optional third-party integrations)."""

    @staticmethod
    def send(phone: str, message: str) -> str:
        if settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN and settings.TWILIO_PHONE_NUMBER:
            try:
                from twilio.rest import Client
                client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
                client.messages.create(body=message, from_=settings.TWILIO_PHONE_NUMBER, to=phone)
                return "delivered"
            except Exception as e:
                print(f"[SMS] Twilio send to {phone} failed: {e}")
                return "failed"

        log_msg = f"[{datetime.now(timezone.utc).isoformat()}] [MOCK SMS] To: {phone} | Msg: {message}\n"
        print(log_msg.strip())
        try:
            with open("mock_sms_log_brevo.txt", "a", encoding="utf-8") as f:
                f.write(log_msg)
        except Exception:
            pass
        return "delivered"
