import os
from dotenv import load_dotenv
load_dotenv()
import httpx
import jwt
from typing import Optional, Tuple
from fastapi import FastAPI, Request, Response, HTTPException, status
from fastapi.responses import StreamingResponse

app = FastAPI(title="Travel OS API Gateway", version="1.0.0")

JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-travel-os-jwt-signing-key-2026")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")

# Downstream services routing configurations
SERVICES = {
    "/api/v1/auth": os.getenv("AUTH_SERVICE_URL", "http://localhost:8001"),
    "/api/v1/catalogue": os.getenv("CATALOGUE_SERVICE_URL", "http://localhost:8002"),
    "/api/v1/bookings": os.getenv("BOOKING_SERVICE_URL", "http://localhost:8003"),
    "/api/v1/invoices": os.getenv("BOOKING_SERVICE_URL", "http://localhost:8003"),
    "/api/v1/crm": os.getenv("CRM_SERVICE_URL", "http://localhost:8004"),
    "/api/v1/operations": os.getenv("OPERATIONS_SERVICE_URL", "http://localhost:8005"),
    "/api/v1/ai": os.getenv("AI_SERVICE_URL", "http://localhost:8006"),
}

# Client to perform proxy downstream calls
client = httpx.AsyncClient(timeout=30.0)

@app.on_event("shutdown")
async def shutdown_event():
    await client.aclose()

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

@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def gateway_proxy(path: str, request: Request):
    full_path = f"/{path}"
    
    # 1. Resolve target downstream microservice
    target_service_url = None
    for prefix, url in SERVICES.items():
        if full_path.startswith(prefix):
            target_service_url = url
            break
            
    if not target_service_url:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service API route not found")

    method = request.method
    auth_header = request.headers.get("Authorization")
    
    user_id = None
    roles = None
    permissions = None

    # 2. Enforce Authentication if the route is not public
    if not is_public_endpoint(full_path, method):
        user_id, roles, permissions = authenticate_jwt(auth_header)
        if not user_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing authentication credentials")

    # 3. Formulate downstream request details and headers
    headers = dict(request.headers)
    # Remove standard host to avoid downstream service confusion
    if "host" in headers:
        del headers["host"]
        
    # Inject authenticated user contexts
    if user_id:
        headers["X-User-Id"] = user_id
    if roles:
        headers["X-User-Roles"] = roles
    if permissions:
        headers["X-User-Permissions"] = permissions

    # Forward body data
    body = await request.body()
    query_params = request.query_params

    # Build downstream request URL
    downstream_url = f"{target_service_url}{full_path}"

    try:
        # 4. Invoke target microservice
        req = client.build_request(
            method=method,
            url=downstream_url,
            headers=headers,
            params=query_params,
            content=body
        )
        response = await client.send(req, stream=True)
        
        # 5. Return downstream stream response
        return StreamingResponse(
            response.aiter_raw(),
            status_code=response.status_code,
            headers=dict(response.headers)
        )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Error connecting downstream: {exc}"
        )
