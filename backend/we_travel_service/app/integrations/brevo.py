from ..config import settings


class BrevoClient:
    @staticmethod
    def send_transactional(to: str, subject: str, body: str, template_id: int = None, params: dict = None):
        if not settings.BREVO_API_KEY:
            return
        try:
            import sib_api_v3_sdk
            from sib_api_v3_sdk.rest import ApiException

            configuration = sib_api_v3_sdk.Configuration()
            configuration.api_key["api-key"] = settings.BREVO_API_KEY

            api_instance = sib_api_v3_sdk.TransactionalEmailsApi(
                sib_api_v3_sdk.ApiClient(configuration)
            )
            sender = {"name": settings.BREVO_FROM_NAME, "email": settings.BREVO_FROM_EMAIL}
            to_list = [{"email": to}]

            if template_id:
                email = sib_api_v3_sdk.SendSmtpEmail(
                    to=to_list,
                    sender=sender,
                    template_id=template_id,
                    params=params or {},
                )
            else:
                email = sib_api_v3_sdk.SendSmtpEmail(
                    to=to_list,
                    sender=sender,
                    subject=subject,
                    html_content=f"<p>{body}</p>",
                )

            api_instance.send_transac_email(email)
        except Exception:
            pass
