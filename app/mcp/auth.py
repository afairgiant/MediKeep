"""ASGI entry point for /mcp: gates, transport checks and authentication.

Runs before the MCP SDK sees a request, in this order:
1. feature flag and instance switch -> 404 (configuration, not data)
2. Host and Origin, HTTPS, declared body size
3. per-IP limit on failed authentication -> 429
4. bearer token -> one uniform 401 for every failure
5. concurrency cap, then the SDK

Only the Authorization header is read: session cookies and ?token= are never
credentials here.
"""

import asyncio
from typing import Any, Optional

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app.core.config import settings
from app.core.logging.config import get_logger
from app.core.logging.helpers import log_security_event
from app.core.utils.client_ip import get_client_ip
from app.core.utils.rate_limit import SlidingWindowRateLimiter
from app.mcp.instance import is_instance_enabled
from app.mcp.server import (
    CONCURRENCY_WAIT_SECONDS,
    MAX_REQUEST_BODY_BYTES,
    get_runtime,
)
from app.mcp.transport import is_allowed_host, is_allowed_origin, is_secure_enough

logger = get_logger(__name__, "security")

# Where the authenticated principal is handed to the SDK's tool handlers, which
# see the HTTP request as ctx.request.
PRINCIPAL_SCOPE_KEY = "mcp.principal"

UNAUTHORIZED_HEADERS = {"WWW-Authenticate": 'Bearer error="invalid_token"'}

failed_auth_limiter = SlidingWindowRateLimiter(
    max_requests=settings.LOGIN_MAX_FAILED_ATTEMPTS_PER_IP,
    window_seconds=settings.LOGIN_FAILED_WINDOW_MINUTES * 60,
)


def _json(status_code: int, body: dict, headers: Optional[dict] = None) -> JSONResponse:
    return JSONResponse(body, status_code=status_code, headers=headers)


def not_found_response() -> JSONResponse:
    """The JSON 404 for MCP paths that are switched off or do not exist yet."""
    return _json(404, {"detail": "Not Found"})


def _bearer_token(request: Request) -> Optional[str]:
    scheme, _, credentials = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not credentials.strip():
        return None
    return credentials.strip()


def _declared_body_too_large(request: Request) -> bool:
    declared = request.headers.get("content-length")
    if declared is None:
        return False  # streamed bodies are capped by the SDK's own limit
    try:
        return int(declared) > MAX_REQUEST_BODY_BYTES
    except ValueError:
        return True


class McpGateway:
    """The ASGI app mounted at /mcp."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        request = Request(scope, receive)

        rejection = self._check_request(request)
        if rejection is not None:
            await rejection(scope, receive, send)
            return

        client_ip = get_client_ip(request)
        if failed_auth_limiter.get_remaining_requests(client_ip) == 0:
            log_security_event(
                logger,
                "mcp_auth_rate_limited",
                request,
                "Too many failed MCP authentication attempts",
            )
            response = _json(
                429,
                {"error": "rate_limited"},
                failed_auth_limiter.rate_limit_headers(client_ip),
            )
            await response(scope, receive, send)
            return

        token = _bearer_token(request)
        principal = await self.authenticate(token) if token else None
        if principal is None:
            failed_auth_limiter.is_allowed(client_ip)
            log_security_event(
                logger,
                "mcp_auth_failed",
                request,
                "MCP request without a valid token",
                reason="missing_token" if token is None else "invalid_token",
            )
            response = _json(401, {"error": "invalid_token"}, UNAUTHORIZED_HEADERS)
            await response(scope, receive, send)
            return

        await self._forward(scope, receive, send, principal)

    def _check_request(self, request: Request) -> Optional[JSONResponse]:
        if not is_instance_enabled():
            return not_found_response()
        if not is_allowed_host(request):
            return self._reject(request, 421, "invalid_host")
        if not is_allowed_origin(request):
            return self._reject(request, 403, "invalid_origin")
        if not is_secure_enough(request):
            return self._reject(request, 403, "https_required")
        if _declared_body_too_large(request):
            return self._reject(request, 413, "request_too_large")
        return None

    @staticmethod
    def _reject(request: Request, status_code: int, reason: str) -> JSONResponse:
        log_security_event(
            logger,
            "mcp_request_rejected",
            request,
            "MCP request rejected",
            reason=reason,
        )
        return _json(status_code, {"error": reason})

    async def authenticate(self, _token: str) -> Optional[Any]:
        """The principal a bearer token belongs to, or None.

        No token store exists yet (it arrives in phase 2), so nothing is valid.
        """
        return None

    async def _forward(
        self, scope: Scope, receive: Receive, send: Send, principal: Any
    ) -> None:
        runtime = get_runtime()
        if runtime is None:
            await _json(503, {"error": "unavailable"})(scope, receive, send)
            return
        try:
            await asyncio.wait_for(
                runtime.slots.acquire(), timeout=CONCURRENCY_WAIT_SECONDS
            )
        except asyncio.TimeoutError:
            response = _json(429, {"error": "busy"}, {"Retry-After": "1"})
            await response(scope, receive, send)
            return
        try:
            scope[PRINCIPAL_SCOPE_KEY] = principal
            await runtime.manager.handle_request(scope, receive, send)
        finally:
            runtime.slots.release()
