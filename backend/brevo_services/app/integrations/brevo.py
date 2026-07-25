from ..config import settings


class BrevoClient:
    """Thin wrapper around the Brevo (Sendinblue) transactional email API.
    No-ops (returns False) when BREVO_API_KEY isn't configured, so callers
    fall back to SMTPClient instead."""

    @staticmethod
    def is_configured() -> bool:
        return bool(settings.BREVO_API_KEY)

    @staticmethod
    def send(to: str, subject: str, html_content: str) -> bool:
        if not settings.BREVO_API_KEY:
            return False
        try:
            import sib_api_v3_sdk
            from sib_api_v3_sdk.rest import ApiException

            configuration = sib_api_v3_sdk.Configuration()
            configuration.api_key["api-key"] = settings.BREVO_API_KEY

            api_instance = sib_api_v3_sdk.TransactionalEmailsApi(sib_api_v3_sdk.ApiClient(configuration))
            sender = {"name": settings.BREVO_FROM_NAME, "email": settings.BREVO_FROM_EMAIL}
            email = sib_api_v3_sdk.SendSmtpEmail(
                to=[{"email": to}], sender=sender, subject=subject, html_content=html_content
            )
            api_instance.send_transac_email(email)
            return True
        except Exception as e:
            print(f"[Brevo] Failed to send to {to}: {e}")
            return False
