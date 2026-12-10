"""Fixtures for the MCP tests."""

# Fixtures request other fixtures for their side effects, by name.
# pylint: disable=unused-argument,redefined-outer-name

import json
import logging
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from typing import Optional

import pytest
from sqlalchemy.orm import Session, sessionmaker
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from app.core.config import settings
from app.core.logging.config import MedicalRecordsJSONFormatter
from app.mcp import db as mcp_db
from app.mcp.auth import McpGateway, failed_auth_limiter, token_request_limiter
from app.mcp.deletes import delete_limiter
from app.mcp.principal import McpPrincipal
from app.mcp.scopes import AccessLevel
from app.mcp.server import mcp_lifespan
from app.mcp.writes import write_limiter
from app.models.mcp import McpUserAccess
from app.models.models import Patient, User
from app.services import mcp_token_service
from app.services.mcp_token_service import AuthResult
from app.services.patient_management import PatientManagementService

GOOD_TOKEN = "test-good-token"
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "1"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}
STUB_PRINCIPAL = McpPrincipal(
    user_id=1,
    token_id=1,
    token_name="stub",
    token_prefix="abcdef",
    expires_at=datetime(2030, 1, 1),
    scopes={"patient": AccessLevel.READ},
    patient_ids=(1,),
)


class JsonLog(logging.Handler):
    """The lines a logger writes with the file formatter, which drops unlisted fields."""

    def __init__(self):
        super().__init__()
        self.setFormatter(MedicalRecordsJSONFormatter())
        self.lines = []

    def emit(self, record):
        self.lines.append(json.loads(self.format(record)))


class AcceptingGateway(McpGateway):
    """Accepts one fixed token without a database, for transport tests."""

    async def authenticate(self, token: str, client_ip: str) -> AuthResult:
        if token == GOOD_TOKEN:
            return AuthResult(STUB_PRINCIPAL)
        return AuthResult(None, "invalid_token")


@pytest.fixture
def mcp_enabled(monkeypatch):
    """Feature flag and instance switch on; plain HTTP allowed unless a test says otherwise."""
    monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", True)
    monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", True)
    monkeypatch.setattr(settings, "MCP_ALLOWED_HOSTS", ["testserver", "localhost"])
    monkeypatch.setattr(settings, "MCP_ALLOW_INSECURE_HTTP", True)
    failed_auth_limiter.reset()
    token_request_limiter.reset()
    write_limiter.reset()
    delete_limiter.reset()
    yield
    failed_auth_limiter.reset()
    token_request_limiter.reset()
    write_limiter.reset()
    delete_limiter.reset()


@pytest.fixture
def mcp_https_required(mcp_enabled, monkeypatch):
    """As mcp_enabled, but plain HTTP is refused."""
    monkeypatch.setattr(settings, "MCP_ALLOW_INSECURE_HTTP", False)


@pytest.fixture
def mcp_db_sessions(test_db_engine, monkeypatch):
    """The gateway and tools open their sessions on the test database."""
    monkeypatch.setattr(
        mcp_db, "session_factory", sessionmaker(bind=test_db_engine, autoflush=False)
    )


@pytest.fixture
def gateway_client(mcp_enabled, mcp_db_sessions):
    """The /mcp gateway on its own, without app startup."""
    return TestClient(McpGateway())


def sdk_test_app(gateway: Optional[McpGateway] = None) -> Starlette:
    """A gateway in front of the SDK session manager, run by the lifespan."""

    @asynccontextmanager
    async def lifespan(_app):
        async with mcp_lifespan():
            yield

    return Starlette(
        routes=[Route("/mcp", gateway or AcceptingGateway())], lifespan=lifespan
    )


@pytest.fixture
def sdk_client(mcp_enabled):
    """A client for sdk_test_app() with the accepting gateway, with MCP enabled."""
    with TestClient(sdk_test_app()) as test_client:
        yield test_client


@pytest.fixture
def mcp_client(mcp_enabled, mcp_db_sessions):
    """The real gateway, tokens and tools in front of the SDK, on the test database."""
    with TestClient(sdk_test_app(McpGateway())) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Users, patients and tokens
# ---------------------------------------------------------------------------


def make_patient(db: Session, user: User, first_name: str = "Test") -> Patient:
    """A patient owned by user (not their self-record, so a user can have several)."""
    return PatientManagementService(db).create_patient(
        user,
        {"first_name": first_name, "last_name": "User", "birth_date": date(1990, 1, 1)},
    )


def grant_access(
    db: Session,
    user: User,
    scopes: Optional[dict] = None,
    *,
    allowed: bool = True,
    enabled: bool = True,
) -> McpUserAccess:
    """Give user an access row directly, as the admin and user APIs would."""
    row = db.query(McpUserAccess).filter(McpUserAccess.user_id == user.id).first()
    if row is None:
        row = McpUserAccess(user_id=user.id)
        db.add(row)
    row.allowed = allowed
    row.enabled = enabled
    row.scopes = {"patient": "read"} if scopes is None else scopes
    db.commit()
    return row


def issue_token(
    db: Session, user: User, patients: list[Patient], name: str = "Laptop"
) -> tuple:
    """A token for user through the token service; returns (token, secret)."""
    return mcp_token_service.create_token(
        db,
        user,
        name=name,
        expires_in_days=30,
        patient_ids=[p.id for p in patients],
        scopes=None,
    )


@pytest.fixture
def mcp_user(db_session, test_user, mcp_enabled):
    """test_user, allowed with MCP on and patient:read, with one patient."""
    patient = make_patient(db_session, test_user)
    grant_access(db_session, test_user)
    return test_user, patient


@pytest.fixture
def issued_token(db_session, mcp_user):
    """(token, secret, user, patient) for mcp_user's one patient."""
    user, patient = mcp_user
    token, secret = issue_token(db_session, user, [patient])
    return token, secret, user, patient


def expire(db: Session, token, days_ago: int = 1) -> None:
    token.expires_at = mcp_token_service.utcnow() - timedelta(days=days_ago)
    db.commit()


# ---------------------------------------------------------------------------
# A user with one of every record, for the read-tool tests
# ---------------------------------------------------------------------------


def call_tool(client, secret, tool, arguments=None):
    """tools/call through the SDK; returns the JSON-RPC result (isError, content, ...)."""
    response = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments or {}},
        },
        headers={
            **MCP_HEADERS,
            "MCP-Protocol-Version": "2025-11-25",
            "Authorization": f"Bearer {secret}",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["result"]


def tool_data(client, secret, tool, arguments=None):
    """A tool's structured output, asserting the call succeeded."""
    result = call_tool(client, secret, tool, arguments)
    assert result.get("isError") is not True, result
    return result["structuredContent"]


def tool_error(client, secret, tool, arguments=None):
    """A tool's error text, asserting the call failed as a tool result."""
    result = call_tool(client, secret, tool, arguments)
    assert result.get("isError") is True, result
    return result["content"][0]["text"]


class World:
    """mcp_user's patient with one of every record, and a token that reads them all."""

    def __init__(self, db, user, patient, directory, records, token, secret):
        self.db = db
        self.user = user
        self.patient = patient
        self.directory = directory
        self.records = records
        self.token = token
        self.secret = secret

    def token_with(self, scopes, patients=None, name="Narrow"):
        """Another token of the same user, with these scopes (within the matrix)."""
        return mcp_token_service.create_token(
            self.db,
            self.user,
            name=name,
            expires_in_days=30,
            patient_ids=[p.id for p in (patients or [self.patient])],
            scopes=scopes,
        )

    def set_matrix(self, scopes):
        grant_access(self.db, self.user, scopes)


@pytest.fixture
def world(db_session, mcp_user, mcp_client):
    from tests.mcp.factories import READ_EVERYTHING, make_directory, make_records

    user, patient = mcp_user
    grant_access(db_session, user, dict(READ_EVERYTHING))
    directory = make_directory(db_session)
    records = make_records(db_session, patient, directory)
    token, secret = issue_token(db_session, user, [patient])
    built = World(db_session, user, patient, directory, records, token, secret)
    built.client = mcp_client
    return built
