"""Registers /mcp and the OAuth discovery stubs on the FastAPI app."""

from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.mcp.auth import McpGateway, not_found_response

# MCP clients probe these after a 401. Until MediKeep is an OAuth authorization
# server, answer with JSON, never the web app's index.html.
_OAUTH_DISCOVERY_DOCUMENTS = (
    "oauth-protected-resource",
    "oauth-authorization-server",
    "openid-configuration",
)


async def _no_oauth_discovery(_request: Request) -> JSONResponse:
    return not_found_response()


def register_mcp_routes(app: FastAPI) -> None:
    """Add the MCP routes. Call before setup_static_files(), whose catch-all matches every GET."""
    gateway = McpGateway()
    app.add_route("/mcp", gateway, include_in_schema=False)
    app.add_route("/mcp/", gateway, include_in_schema=False)
    for document in _OAUTH_DISCOVERY_DOCUMENTS:
        app.add_route(
            f"/.well-known/{document}{{rest:path}}",
            _no_oauth_discovery,
            methods=["GET"],
            include_in_schema=False,
        )
