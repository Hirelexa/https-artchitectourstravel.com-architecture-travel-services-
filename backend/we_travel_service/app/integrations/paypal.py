from ..config import settings


class PayPalClient:
    BASE_URL_SANDBOX = "https://api-m.sandbox.paypal.com"
    BASE_URL_LIVE = "https://api-m.paypal.com"

    @classmethod
    def _base_url(cls) -> str:
        return cls.BASE_URL_SANDBOX if settings.PAYPAL_MODE == "sandbox" else cls.BASE_URL_LIVE

    @classmethod
    def _get_access_token(cls) -> str:
        import httpx
        resp = httpx.post(
            f"{cls._base_url()}/v1/oauth2/token",
            data={"grant_type": "client_credentials"},
            auth=(settings.PAYPAL_CLIENT_ID, settings.PAYPAL_CLIENT_SECRET),
        )
        resp.raise_for_status()
        return resp.json()["access_token"]

    @classmethod
    def create_order(cls, amount: float, currency: str = "USD") -> dict:
        import httpx
        token = cls._get_access_token()
        resp = httpx.post(
            f"{cls._base_url()}/v2/checkout/orders",
            json={
                "intent": "CAPTURE",
                "purchase_units": [{"amount": {"currency_code": currency, "value": f"{amount:.2f}"}}],
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        data = resp.json()
        return {"order_id": data["id"], "status": data["status"]}

    @classmethod
    def capture_order(cls, order_id: str) -> dict:
        import httpx
        token = cls._get_access_token()
        resp = httpx.post(
            f"{cls._base_url()}/v2/checkout/orders/{order_id}/capture",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        resp.raise_for_status()
        data = resp.json()
        return {"order_id": data["id"], "status": data["status"]}
