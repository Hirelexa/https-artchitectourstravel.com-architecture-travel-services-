import os
import importlib
import asyncio
from dotenv import load_dotenv
load_dotenv()
import jwt
from typing import Optional, Tuple
from fastapi import FastAPI, Request, Response, HTTPException, status

app = FastAPI(title="Travel OS API Gateway", version="1.0.0")

JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-travel-os-jwt-signing-key-2026")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")

# Force CATALOGUE_SERVICE_URL to 127.0.0.1:8000 for inter-service communication
os.environ["CATALOGUE_SERVICE_URL"] = "http://127.0.0.1:8000"

# Dynamically load the sub-applications
auth_app = importlib.import_module("backend.auth-service.app.main").app
catalogue_app = importlib.import_module("backend.catalogue-service.app.main").app
booking_app = importlib.import_module("backend.booking-service.app.main").app
crm_app = importlib.import_module("backend.crm-service.app.main").app
operations_app = importlib.import_module("backend.operations-service.app.main").app
ai_app = importlib.import_module("backend.ai-service.app.main").app
trip_app = importlib.import_module("backend.trip-service.app.main").app

def is_public_endpoint(path: str, method: str) -> bool:
    # Match public auth routes
    if path in ["/api/v1/auth/token", "/api/v1/auth/register", "/api/v1/auth/refresh"]:
        return True
    # Match public catalogue read endpoints
    if path.startswith("/api/v1/catalogue/destinations") and method == "GET":
        return True
    if path.startswith("/api/v1/catalogue/trips") and method == "GET":
        return True
    if path.startswith("/api/v1/catalogue/departures") and path.endswith("/availability") and method == "GET":
        return True
    # Allow update-slots without auth for internal calls (e.g. from booking-service)
    if path.startswith("/api/v1/catalogue/departures/") and path.endswith("/update-slots") and method == "PUT":
        return True
    # Match public crm submissions
    if path == "/api/v1/crm/subscribers" and method == "POST":
        return True
    if path == "/api/v1/crm/leads" and method == "POST":
        return True
    # Match public webhooks
    if "/webhooks/" in path:
        return True
    # Match public AI queries
    if path in ["/api/v1/ai/chat", "/api/v1/ai/search"]:
        return True
    # Match public trip catalogue reads
    if path.startswith("/api/v1/trip/trips") and method == "GET":
        return True
    # Match public trip site forms (booking request, contact inquiry, newsletter)
    if path == "/api/v1/trip/bookings" and method == "POST":
        return True
    if path == "/api/v1/trip/inquiries" and method == "POST":
        return True
    if path == "/api/v1/trip/newsletter" and method == "POST":
        return True
    return False

def authenticate_jwt(auth_header: Optional[str]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    if not auth_header or not auth_header.startswith("Bearer "):
        return None, None, None
        
    token = auth_header.split(" ")[1]
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user_id = payload.get("sub")
        roles = ",".join(payload.get("roles", []))
        permissions = ",".join(payload.get("permissions", []))
        return user_id, roles, permissions
    except jwt.PyJWTError:
        return None, None, None

class PrefixRestorerMiddleware:
    """Restores the stripped prefix path so that mounted sub-apps can match routes correctly."""
    def __init__(self, app, prefix: str):
        self.app = app
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            scope["path"] = self.prefix + scope["path"]
            if "raw_path" in scope:
                scope["raw_path"] = self.prefix.encode("utf-8") + scope["raw_path"]
        await self.app(scope, receive, send)

class GatewayAuthMiddleware:
    """Validates JWT auth for protected routes and injects authentication headers into the ASGI scope."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            method = scope["method"]
            path = scope["path"]

            # CORS preflight requests never carry credentials, so they must never
            # be auth-gated here. Blocking them raw-ASGI style skips the mounted
            # sub-app's own CORSMiddleware, so the OPTIONS response comes back
            # without Access-Control-Allow-Origin and the browser reports it as a
            # CORS failure instead of the 401 it actually is.
            if method == "OPTIONS":
                await self.app(scope, receive, send)
                return

            # Extract Authorization header
            auth_header = None
            for k, v in scope.get("headers", []):
                if k == b"authorization":
                    auth_header = v.decode("utf-8")
                    break
            
            # Check authentication requirements
            if not is_public_endpoint(path, method):
                user_id, roles, permissions = authenticate_jwt(auth_header)
                if not user_id:
                    # Return 401 response directly via ASGI
                    await send({
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [
                            (b"content-type", b"application/json"),
                        ]
                    })
                    await send({
                        "type": "http.response.body",
                        "body": b'{"detail": "Invalid or missing authentication credentials"}'
                    })
                    return
                
                # Copy existing headers and inject authenticated user info
                headers = list(scope["headers"])
                # Remove host to let the sub-app handle it locally
                headers = [(k, v) for k, v in headers if k != b"host"]
                headers.append((b"x-user-id", user_id.encode("utf-8")))
                if roles:
                    headers.append((b"x-user-roles", roles.encode("utf-8")))
                if permissions:
                    headers.append((b"x-user-permissions", permissions.encode("utf-8")))
                scope["headers"] = headers
                
        await self.app(scope, receive, send)

# Register the global auth and header-injection middleware
app.add_middleware(GatewayAuthMiddleware)

@app.on_event("startup")
async def startup_event():
    # Dynamically trigger startup/lifetime events of all sub-applications
    for sub_app in [auth_app, catalogue_app, booking_app, crm_app, operations_app, ai_app, trip_app]:
        for handler in sub_app.router.on_startup:
            if asyncio.iscoroutinefunction(handler):
                await handler()
            else:
                handler()

# Mount each microservice under its respective API prefix
app.mount("/api/v1/auth", PrefixRestorerMiddleware(auth_app, "/api/v1/auth"))
app.mount("/api/v1/catalogue", PrefixRestorerMiddleware(catalogue_app, "/api/v1/catalogue"))
app.mount("/api/v1/bookings", PrefixRestorerMiddleware(booking_app, "/api/v1/bookings"))
app.mount("/api/v1/invoices", PrefixRestorerMiddleware(booking_app, "/api/v1/invoices"))
app.mount("/api/v1/crm", PrefixRestorerMiddleware(crm_app, "/api/v1/crm"))
app.mount("/api/v1/operations", PrefixRestorerMiddleware(operations_app, "/api/v1/operations"))
app.mount("/api/v1/ai", PrefixRestorerMiddleware(ai_app, "/api/v1/ai"))
app.mount("/api/v1/trip", PrefixRestorerMiddleware(trip_app, "/api/v1/trip"))
