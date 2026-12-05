"""The /mcp endpoint: gates, transport checks and authentication (phase 1)."""

import asyncio
from types import SimpleNamespace

import mcp_types
import pytest
from mcp.server.lowlevel import Server
from starlette.requests import Request
from starlette.testclient import TestClient

from app.core.config import settings
from app.core.utils.security import create_access_token
from app.mcp import auth as mcp_auth
from app.mcp import server as mcp_server
from app.mcp.auth import McpGateway, _declared_body_too_large, failed_auth_limiter
from app.mcp.transport import is_allowed_host
from tests.mcp.conftest import (
    GOOD_TOKEN,
    INITIALIZE,
    MCP_HEADERS,
    STUB_PRINCIPAL,
    AcceptingGateway,
    sdk_test_app,
)


def _post(client, headers=None, **kwargs):
    return client.post(
        "/", json=INITIALIZE, headers={**MCP_HEADERS, **(headers or {})}, **kwargs
    )


class TestConfigurationGates:
    def test_flag_off_is_not_found_even_with_instance_on(
        self, gateway_client, monkeypatch
    ):
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", False)
        bare = _post(gateway_client)
        with_token = _post(gateway_client, {"Authorization": "Bearer anything"})
        assert bare.status_code == with_token.status_code == 404
        assert bare.json() == with_token.json() == {"detail": "Not Found"}

    def test_instance_off_is_not_found(self, gateway_client, monkeypatch):
        monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", False)
        assert _post(gateway_client).status_code == 404
        assert gateway_client.get("/").status_code == 404

    def test_instance_switch_takes_effect_without_restart(
        self, gateway_client, monkeypatch
    ):
        assert _post(gateway_client).status_code == 401
        monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", False)
        assert _post(gateway_client).status_code == 404
        monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", True)
        assert _post(gateway_client).status_code == 401


class TestUniformUnauthorized:
    def test_every_credential_gets_the_same_401(self, gateway_client):
        session_jwt = create_access_token(data={"sub": "someone", "typ": "access"})
        attempts = [
            _post(gateway_client),
            _post(gateway_client, {"Authorization": "Bearer garbage"}),
            _post(gateway_client, {"Authorization": f"Bearer {session_jwt}"}),
            _post(gateway_client, {"Authorization": "Basic dXNlcjpwYXNz"}),
            _post(gateway_client, {"Authorization": "Bearer "}),
            _post(gateway_client, {"Cookie": f"medapp_session={session_jwt}"}),
            gateway_client.post(
                f"/?token={session_jwt}", json=INITIALIZE, headers=MCP_HEADERS
            ),
        ]
        for response in attempts:
            assert response.status_code == 401
            assert response.json() == {"error": "invalid_token"}
            assert (
                response.headers["www-authenticate"] == 'Bearer error="invalid_token"'
            )

    def test_failures_are_logged_without_the_token(self, gateway_client, monkeypatch):
        calls = []
        monkeypatch.setattr(
            mcp_auth, "log_security_event", lambda *a, **kw: calls.append((a, kw))
        )
        _post(gateway_client, {"Authorization": "Bearer secret-value-123"})
        _post(gateway_client)
        assert [c[0][1] for c in calls] == ["mcp_auth_failed", "mcp_auth_failed"]
        assert [c[1]["reason"] for c in calls] == ["malformed_token", "missing_token"]
        assert "secret-value-123" not in repr(calls)


class TestTransportChecks:
    def test_host_not_allowed(self, gateway_client):
        response = _post(gateway_client, {"Host": "evil.example"})
        assert response.status_code == 421
        assert response.json() == {"error": "invalid_host"}

    def test_host_port_is_ignored(self, gateway_client):
        assert _post(gateway_client, {"Host": "localhost:8005"}).status_code == 401

    @pytest.mark.usefixtures("mcp_enabled")
    def test_missing_host_header_is_rejected(self):
        assert is_allowed_host(Request({"type": "http", "headers": []})) is False

    def test_foreign_origin_is_rejected(self, gateway_client, monkeypatch):
        monkeypatch.setattr(settings, "CORS_ALLOWED_ORIGINS", ["http://localhost:3000"])
        assert (
            _post(gateway_client, {"Origin": "https://evil.example"}).status_code == 403
        )
        assert (
            _post(gateway_client, {"Origin": "http://localhost:3000"}).status_code
            == 401
        )

    def test_declared_body_over_limit(self, gateway_client):
        response = gateway_client.post(
            "/",
            content=b"{}",
            headers={**MCP_HEADERS, "Content-Length": str(1024 * 1024 + 1)},
        )
        assert response.status_code == 413

    @pytest.mark.parametrize(
        "declared, too_large",
        [
            (None, False),
            ("2", False),
            (str(1024 * 1024), False),
            ("abc", True),
            ("-1", False),
        ],
    )
    def test_declared_length_parsing(self, declared, too_large):
        headers = [] if declared is None else [(b"content-length", declared.encode())]
        request = Request({"type": "http", "headers": headers})
        assert _declared_body_too_large(request) is too_large


@pytest.mark.usefixtures("mcp_https_required")
class TestPlainHttp:
    @staticmethod
    def _client(peer, base_url="http://testserver"):
        return TestClient(McpGateway(), base_url=base_url, client=(peer, 50000))

    def test_plain_http_from_the_network_is_refused(self):
        response = _post(self._client("203.0.113.9"))
        assert response.status_code == 403
        assert response.json() == {"error": "https_required"}

    def test_https_is_accepted(self):
        assert (
            _post(self._client("203.0.113.9", "https://testserver")).status_code == 401
        )

    def test_direct_loopback_is_accepted(self):
        assert _post(self._client("127.0.0.1")).status_code == 401

    def test_proxy_on_same_machine_forwarding_plain_http_is_refused(self):
        response = _post(
            self._client("127.0.0.1"),
            {"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "http"},
        )
        assert response.status_code == 403

    def test_trusted_proxy_forwarding_https_is_accepted(self):
        response = _post(
            self._client("172.18.0.2"),
            {"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https"},
        )
        assert response.status_code == 401

    def test_untrusted_peer_cannot_claim_https(self):
        response = _post(self._client("203.0.113.9"), {"X-Forwarded-Proto": "https"})
        assert response.status_code == 403

    def test_operator_can_allow_plain_http(self, monkeypatch):
        monkeypatch.setattr(settings, "MCP_ALLOW_INSECURE_HTTP", True)
        assert _post(self._client("203.0.113.9")).status_code == 401


class TestFailedAuthLimit:
    def test_repeated_failures_from_one_ip_are_limited(
        self, gateway_client, monkeypatch
    ):
        monkeypatch.setattr(failed_auth_limiter, "max_requests", 3)
        calls = []
        monkeypatch.setattr(
            mcp_auth, "log_security_event", lambda *a, **kw: calls.append(a[1])
        )
        statuses = [
            _post(gateway_client, {"Authorization": "Bearer wrong"}).status_code
            for _ in range(4)
        ]
        assert statuses == [401, 401, 401, 429]
        limited = _post(gateway_client, {"Authorization": "Bearer wrong"})
        assert int(limited.headers["retry-after"]) >= 1
        assert "mcp_auth_rate_limited" in calls

    def test_a_request_without_a_token_is_not_a_failed_attempt(
        self, gateway_client, monkeypatch
    ):
        # Clients may probe without one first; that guesses nothing
        monkeypatch.setattr(failed_auth_limiter, "max_requests", 1)
        statuses = [_post(gateway_client, {}).status_code for _ in range(3)]
        assert statuses == [401, 401, 401]
        assert failed_auth_limiter.get_remaining_requests("testclient") == 1


class TestForwardingToTheSdk:
    def test_authenticated_initialize_reaches_the_sdk(self, sdk_client):
        response = sdk_client.post(
            "/mcp",
            json=INITIALIZE,
            headers={**MCP_HEADERS, "Authorization": f"Bearer {GOOD_TOKEN}"},
        )
        assert response.status_code == 200
        assert response.json()["result"]["serverInfo"]["name"] == "MediKeep"

    @pytest.mark.usefixtures("mcp_enabled")
    def test_tool_handlers_can_read_the_principal(self, monkeypatch):
        seen = []

        async def list_tools(ctx, _params):
            seen.append(ctx.request.scope.get(mcp_auth.PRINCIPAL_SCOPE_KEY))
            return mcp_types.ListToolsResult(tools=[])

        monkeypatch.setattr(
            mcp_server,
            "build_server",
            lambda: Server("probe", on_list_tools=list_tools),
        )
        with TestClient(sdk_test_app()) as client:
            response = client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                headers={
                    **MCP_HEADERS,
                    "Authorization": f"Bearer {GOOD_TOKEN}",
                    "MCP-Protocol-Version": "2025-11-25",
                },
            )
        assert response.status_code == 200, response.text
        assert seen == [STUB_PRINCIPAL]

    def test_streamed_body_over_limit_is_rejected_by_the_sdk(self, sdk_client):
        def chunks():
            yield b'{"jsonrpc": "2.0", "pad": "'
            for _ in range(1100):
                yield b"x" * 1024
            yield b'"}'

        response = sdk_client.post(
            "/mcp",
            content=chunks(),
            headers={
                **MCP_HEADERS,
                "Content-Type": "application/json",
                "Authorization": f"Bearer {GOOD_TOKEN}",
            },
        )
        assert response.status_code == 413

    @pytest.mark.usefixtures("mcp_enabled")
    def test_busy_server_answers_429(self, monkeypatch):
        full = SimpleNamespace(slots=asyncio.Semaphore(0), manager=None)
        monkeypatch.setattr(mcp_auth, "get_runtime", lambda: full)
        monkeypatch.setattr(mcp_auth, "CONCURRENCY_WAIT_SECONDS", 0.05)
        response = _post(
            TestClient(AcceptingGateway()), {"Authorization": f"Bearer {GOOD_TOKEN}"}
        )
        assert response.status_code == 429
        assert response.json() == {"error": "busy"}

    @pytest.mark.usefixtures("mcp_enabled")
    def test_not_running_answers_503(self, monkeypatch):
        monkeypatch.setattr(mcp_auth, "get_runtime", lambda: None)
        response = _post(
            TestClient(AcceptingGateway()), {"Authorization": f"Bearer {GOOD_TOKEN}"}
        )
        assert response.status_code == 503


class TestAppRoutes:
    """/mcp and the discovery stubs as registered on the real app."""

    def test_mcp_paths_are_routed_to_the_gateway(self, client, monkeypatch):
        # Set after `client` starts the app: startup re-reads the instance switch
        monkeypatch.setattr(settings, "FEATURE_MCP_ENABLED", True)
        monkeypatch.setattr(settings, "MCP_INSTANCE_ENABLED", True)
        monkeypatch.setattr(settings, "MCP_ALLOWED_HOSTS", ["testserver"])
        monkeypatch.setattr(settings, "MCP_ALLOW_INSECURE_HTTP", True)
        for path in ("/mcp", "/mcp/"):
            response = client.post(path, json=INITIALIZE, headers=MCP_HEADERS)
            assert response.status_code == 401, path

    @pytest.mark.parametrize(
        "path",
        [
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-protected-resource/mcp",
            "/.well-known/oauth-authorization-server",
            "/.well-known/openid-configuration",
        ],
    )
    def test_oauth_discovery_is_json_404_not_the_web_app(self, client, path):
        response = client.get(path)
        assert response.status_code == 404
        assert response.headers["content-type"].startswith("application/json")
