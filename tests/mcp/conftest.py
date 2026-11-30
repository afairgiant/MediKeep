"""Fixtures for the MCP tests."""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

from contextlib import asynccontextmanager
from typing import Any, Optional

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from app.core.config import settings
from app.mcp.auth import McpGateway, failed_auth_limiter
from app.mcp.server import mcp_lifespan

GOOD_TOKEN = "test-good-token"


class AcceptingGateway(McpGateway):
    """Accepts one fixed token, standing in for the phase-2 token store."""

    async def authenticate(self, token: str) -> Optional[Any]:
        return {"token": token} if token == GOOD_TOKEN else None


@pytest.fixture
def mcp_enabled(monkeypatch):
    """Feature flag and instance switch on; plain HTTP allowed unless a test says otherwise."""
    monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", True)
    monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", True)
    monkeypatch.setattr(settings, "MCP_ALLOWED_HOSTS", ["testserver", "localhost"])
    monkeypatch.setattr(settings, "MCP_ALLOW_INSECURE_HTTP", True)
    failed_auth_limiter.reset()
    yield
    failed_auth_limiter.reset()


@pytest.fixture
def mcp_https_required(mcp_enabled, monkeypatch):
    """As mcp_enabled, but plain HTTP is refused."""
    monkeypatch.setattr(settings, "MCP_ALLOW_INSECURE_HTTP", False)


@pytest.fixture
def gateway_client(mcp_enabled):
    """The /mcp gateway on its own: no database, no app startup."""
    return TestClient(McpGateway())


def sdk_test_app() -> Starlette:
    """An accepting gateway in front of the SDK session manager, run by the lifespan."""

    @asynccontextmanager
    async def lifespan(_app):
        async with mcp_lifespan():
            yield

    return Starlette(routes=[Route("/mcp", AcceptingGateway())], lifespan=lifespan)


@pytest.fixture
def sdk_client(mcp_enabled):
    """A client for sdk_test_app(), with MCP enabled."""
    with TestClient(sdk_test_app()) as test_client:
        yield test_client
