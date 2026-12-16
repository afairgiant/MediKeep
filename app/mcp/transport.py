"""Transport checks for /mcp: Host and Origin (DNS-rebinding protection), HTTPS."""

import ipaddress
from typing import Optional

from starlette.requests import Request

from app.core.config import settings

# Any of these from a trusted proxy means the request was forwarded, so the
# socket peer is the proxy and says nothing about the real client.
_FORWARDING_HEADERS = ("x-forwarded-for", "x-forwarded-proto", "x-real-ip", "forwarded")


def _host_without_port(host: str) -> str:
    host = host.strip().lower()
    if host.startswith("["):  # [::1]:8000
        end = host.find("]")
        return host[1:end] if end != -1 else host
    if host.count(":") == 1:  # name:port or ipv4:port; a bare IPv6 has more
        return host.split(":", 1)[0]
    return host


def is_allowed_host(request: Request) -> bool:
    """The Host header names this server (MCP_ALLOWED_HOSTS, port ignored)."""
    host = request.headers.get("host")
    if not host:
        return False
    return _host_without_port(host) in settings.MCP_ALLOWED_HOSTS


def is_allowed_origin(request: Request) -> bool:
    """No Origin (non-browser clients), or one of CORS_ALLOWED_ORIGINS."""
    origin = request.headers.get("origin")
    if origin is None:
        return True
    allowed = {o.rstrip("/") for o in settings.CORS_ALLOWED_ORIGINS}
    return origin.rstrip("/") in allowed


def _peer_address(request: Request) -> Optional[ipaddress._BaseAddress]:
    peer = request.client.host if request.client else None
    if not peer:
        return None
    try:
        return ipaddress.ip_address(peer)
    except ValueError:
        return None


def is_secure_enough(request: Request) -> bool:
    """HTTPS, a direct loopback connection, or plain HTTP explicitly allowed.

    A request forwarded by a trusted proxy is judged by X-Forwarded-Proto, never
    by the proxy's own address: a proxy on the same machine connects from
    loopback, and would otherwise let plain-HTTP traffic from anywhere through.
    """
    if settings.MCP_ALLOW_INSECURE_HTTP:
        return True

    peer = _peer_address(request)
    trusted_peer = peer is not None and any(
        peer in network for network in settings.TRUSTED_PROXY_NETWORKS
    )
    if trusted_peer and any(name in request.headers for name in _FORWARDING_HEADERS):
        proto = request.headers.get("x-forwarded-proto", "")
        return proto.split(",")[0].strip().lower() == "https"

    if request.url.scheme == "https":
        return True
    return peer is not None and peer.is_loopback
