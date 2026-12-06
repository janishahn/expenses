import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException
from starlette.requests import Request

from expenses.core.body_limit import BodySizeLimitMiddleware
from expenses.core.config import get_settings


@pytest.fixture
def api_client(anonymous_api_client: TestClient) -> TestClient:
    return anonymous_api_client


def _credentials(username: str, password: str) -> dict[str, str]:
    return {"username": username, "password": password}


def _csrf_headers(api_client: TestClient) -> dict[str, str]:
    response = api_client.get("/api/csrf")
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json()["token"]}


def test_bootstrap_status_reports_setup_required_and_blocks_login_signup(
    api_client: TestClient,
) -> None:
    response = api_client.get("/api/auth/bootstrap-status")
    assert response.status_code == 200
    assert response.json() == {
        "setup_required": True,
        "setup_allowed": True,
        "setup_token_required": False,
        "signup_allowed": False,
        "ai_features": [],
        "authenticated": False,
        "user": None,
        "uncategorized_count": None,
    }

    login = api_client.post("/api/auth/login", json=_credentials("admin", "pw"))
    assert login.status_code == 409
    assert "set-cookie" not in login.headers

    signup = api_client.post("/api/auth/signup", json=_credentials("member", "pw"))
    assert signup.status_code == 409
    assert "set-cookie" not in signup.headers

    me = api_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json() == {"authenticated": False, "user": None}


def test_setup_creates_bootstrap_admin_user_one_and_is_one_time(
    api_client: TestClient,
) -> None:
    setup = api_client.post(
        "/api/auth/setup", json=_credentials("bootstrap", "pw-12345")
    )
    assert setup.status_code == 200
    assert setup.json() == {
        "authenticated": True,
        "user": {
            "id": 1,
            "username": "bootstrap",
            "is_admin": True,
            "expenses_enabled": True,
            "portfolio_enabled": False,
            "phone_tabs": None,
        },
    }

    cookie_name = get_settings().auth_session_cookie_name
    set_cookie = setup.headers.get("set-cookie", "")
    assert f"{cookie_name}=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie
    assert "Max-Age=" in set_cookie

    me = api_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json() == {
        "authenticated": True,
        "user": {
            "id": 1,
            "username": "bootstrap",
            "is_admin": True,
            "expenses_enabled": True,
            "portfolio_enabled": False,
            "phone_tabs": None,
        },
    }

    status_after_setup = api_client.get("/api/auth/bootstrap-status")
    assert status_after_setup.status_code == 200
    assert status_after_setup.json() == {
        "setup_required": False,
        "setup_allowed": False,
        "setup_token_required": False,
        "signup_allowed": True,
        "ai_features": [],
        "authenticated": True,
        "user": {
            "id": 1,
            "username": "bootstrap",
            "is_admin": True,
            "expenses_enabled": True,
            "portfolio_enabled": False,
            "phone_tabs": None,
        },
        "uncategorized_count": 0,
    }

    api_client.cookies.clear()
    setup_again = api_client.post(
        "/api/auth/setup", json=_credentials("second", "pw-67890")
    )
    assert setup_again.status_code == 409
    assert "set-cookie" not in setup_again.headers

    me_without_session = api_client.get("/api/auth/me")
    assert me_without_session.status_code == 200
    assert me_without_session.json() == {"authenticated": False, "user": None}


def test_setup_rejects_invalid_payload_without_partial_bootstrap(
    api_client: TestClient,
) -> None:
    invalid = api_client.post("/api/auth/setup", json=_credentials("", "pw-12345"))
    assert invalid.status_code == 422

    status_after_invalid = api_client.get("/api/auth/bootstrap-status")
    assert status_after_invalid.status_code == 200
    assert status_after_invalid.json()["setup_required"] is True


def test_signup_login_duplicate_and_authenticated_signup_denial(
    api_client: TestClient,
) -> None:
    setup = api_client.post(
        "/api/auth/setup", json=_credentials("bootstrap", "pw-12345")
    )
    assert setup.status_code == 200
    api_client.cookies.clear()

    signup = api_client.post(
        "/api/auth/signup", json=_credentials("member", "member-pw")
    )
    assert signup.status_code == 200
    payload = signup.json()
    assert payload == {
        "created": True,
        "user": {
            "username": "member",
            "is_admin": False,
            "expenses_enabled": True,
            "portfolio_enabled": False,
            "phone_tabs": None,
            "id": 2,
        },
    }
    assert "set-cookie" not in signup.headers

    duplicate = api_client.post(
        "/api/auth/signup", json=_credentials("member", "other-pw")
    )
    assert duplicate.status_code == 409
    assert "set-cookie" not in duplicate.headers

    bad_login = api_client.post("/api/auth/login", json=_credentials("member", "wrong"))
    assert bad_login.status_code == 401
    assert "set-cookie" not in bad_login.headers

    unknown_login = api_client.post(
        "/api/auth/login", json=_credentials("missing", "member-pw")
    )
    assert unknown_login.status_code == 401
    assert "set-cookie" not in unknown_login.headers

    login = api_client.post("/api/auth/login", json=_credentials("member", "member-pw"))
    assert login.status_code == 200
    assert login.json() == {
        "authenticated": True,
        "user": {
            "id": 2,
            "username": "member",
            "is_admin": False,
            "expenses_enabled": True,
            "portfolio_enabled": False,
            "phone_tabs": None,
        },
    }

    member_me = api_client.get("/api/auth/me")
    assert member_me.status_code == 200
    assert member_me.json() == {
        "authenticated": True,
        "user": {
            "id": 2,
            "username": "member",
            "is_admin": False,
            "expenses_enabled": True,
            "portfolio_enabled": False,
            "phone_tabs": None,
        },
    }

    denied_signup = api_client.post(
        "/api/auth/signup", json=_credentials("third", "third-pw")
    )
    assert denied_signup.status_code == 403

    me_after_denied_signup = api_client.get("/api/auth/me")
    assert me_after_denied_signup.status_code == 200
    assert me_after_denied_signup.json() == {
        "authenticated": True,
        "user": {
            "id": 2,
            "username": "member",
            "is_admin": False,
            "expenses_enabled": True,
            "portfolio_enabled": False,
            "phone_tabs": None,
        },
    }


def test_logout_revokes_session_and_replayed_cookie_fails(
    api_client: TestClient,
) -> None:
    setup = api_client.post(
        "/api/auth/setup", json=_credentials("bootstrap", "pw-12345")
    )
    assert setup.status_code == 200

    cookie_name = get_settings().auth_session_cookie_name
    raw_token = api_client.cookies.get(cookie_name)
    assert raw_token

    logout = api_client.post("/api/auth/logout", headers=_csrf_headers(api_client))
    assert logout.status_code == 200
    assert logout.json() == {"authenticated": False}

    logout_cookie = logout.headers.get("set-cookie", "")
    assert f"{cookie_name}=" in logout_cookie
    assert "Max-Age=0" in logout_cookie

    me_after_logout = api_client.get("/api/auth/me")
    assert me_after_logout.status_code == 200
    assert me_after_logout.json() == {"authenticated": False, "user": None}

    api_client.cookies.set(cookie_name, raw_token)
    replay_me = api_client.get("/api/auth/me")
    assert replay_me.status_code == 200
    assert replay_me.json() == {"authenticated": False, "user": None}


def test_authenticated_mutation_rejects_missing_bogus_and_wrong_session_csrf(
    api_client: TestClient,
) -> None:
    setup = api_client.post(
        "/api/auth/setup", json=_credentials("bootstrap", "pw-12345")
    )
    assert setup.status_code == 200

    bootstrap_csrf_headers = _csrf_headers(api_client)

    missing_csrf = api_client.post("/api/auth/logout")
    assert missing_csrf.status_code == 400

    still_authenticated = api_client.get("/api/auth/me")
    assert still_authenticated.status_code == 200
    assert still_authenticated.json() == {
        "authenticated": True,
        "user": {
            "id": 1,
            "username": "bootstrap",
            "is_admin": True,
            "expenses_enabled": True,
            "portfolio_enabled": False,
            "phone_tabs": None,
        },
    }

    bogus_csrf = api_client.post(
        "/api/auth/logout",
        headers={"X-CSRF-Token": "bogus"},
    )
    assert bogus_csrf.status_code == 400

    logout_bootstrap = api_client.post(
        "/api/auth/logout", headers=bootstrap_csrf_headers
    )
    assert logout_bootstrap.status_code == 200

    signup = api_client.post(
        "/api/auth/signup", json=_credentials("member", "member-pw")
    )
    assert signup.status_code == 200

    login_member = api_client.post(
        "/api/auth/login", json=_credentials("member", "member-pw")
    )
    assert login_member.status_code == 200

    wrong_session_csrf = api_client.post(
        "/api/auth/logout", headers=bootstrap_csrf_headers
    )
    assert wrong_session_csrf.status_code == 400

    member_me = api_client.get("/api/auth/me")
    assert member_me.status_code == 200
    assert member_me.json() == {
        "authenticated": True,
        "user": {
            "id": 2,
            "username": "member",
            "is_admin": False,
            "expenses_enabled": True,
            "portfolio_enabled": False,
            "phone_tabs": None,
        },
    }

    member_logout = api_client.post(
        "/api/auth/logout", headers=_csrf_headers(api_client)
    )
    assert member_logout.status_code == 200


def test_csrf_tokens_are_invalidated_across_login_and_logout_transitions(
    api_client: TestClient,
) -> None:
    setup = api_client.post(
        "/api/auth/setup", json=_credentials("bootstrap", "pw-12345")
    )
    assert setup.status_code == 200

    api_client.cookies.clear()
    anonymous_csrf_headers = _csrf_headers(api_client)

    login_bootstrap = api_client.post(
        "/api/auth/login",
        json=_credentials("bootstrap", "pw-12345"),
    )
    assert login_bootstrap.status_code == 200

    pre_login_token_rejected = api_client.post(
        "/api/auth/logout",
        headers=anonymous_csrf_headers,
    )
    assert pre_login_token_rejected.status_code == 400

    session_one_csrf_headers = _csrf_headers(api_client)
    logout_one = api_client.post("/api/auth/logout", headers=session_one_csrf_headers)
    assert logout_one.status_code == 200

    login_again = api_client.post(
        "/api/auth/login", json=_credentials("bootstrap", "pw-12345")
    )
    assert login_again.status_code == 200

    stale_post_logout_token = api_client.post(
        "/api/auth/logout",
        headers=session_one_csrf_headers,
    )
    assert stale_post_logout_token.status_code == 400

    fresh_logout = api_client.post(
        "/api/auth/logout", headers=_csrf_headers(api_client)
    )
    assert fresh_logout.status_code == 200


def test_signup_is_disabled_without_operator_opt_in(
    api_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXPENSES_AUTH_SIGNUP_ENABLED", "false")
    get_settings.cache_clear()

    setup = api_client.post(
        "/api/auth/setup", json=_credentials("bootstrap", "pw-12345")
    )
    assert setup.status_code == 200
    api_client.cookies.clear()

    status = api_client.get("/api/auth/bootstrap-status")
    assert status.status_code == 200
    assert status.json()["signup_allowed"] is False

    signup = api_client.post(
        "/api/auth/signup", json=_credentials("member", "member-pw")
    )
    assert signup.status_code == 403


def test_signup_is_enabled_by_default(
    api_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EXPENSES_AUTH_SIGNUP_ENABLED", raising=False)
    get_settings.cache_clear()

    setup = api_client.post(
        "/api/auth/setup", json=_credentials("bootstrap", "pw-12345")
    )
    assert setup.status_code == 200
    api_client.cookies.clear()

    status = api_client.get("/api/auth/bootstrap-status")
    assert status.status_code == 200
    assert status.json()["signup_allowed"] is True

    signup = api_client.post(
        "/api/auth/signup", json=_credentials("member", "member-pw")
    )
    assert signup.status_code == 200


def test_setup_token_is_required_when_configured(
    api_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXPENSES_AUTH_SETUP_TOKEN", "setup-secret")
    get_settings.cache_clear()

    missing = api_client.post(
        "/api/auth/setup", json=_credentials("bootstrap", "pw-12345")
    )
    assert missing.status_code == 403

    setup = api_client.post(
        "/api/auth/setup",
        headers={"X-Setup-Token": "setup-secret"},
        json=_credentials("bootstrap", "pw-12345"),
    )
    assert setup.status_code == 200


@pytest.mark.parametrize(
    ("trusted_proxies", "expect_secure"),
    [(None, False), ("testclient", True)],
)
def test_auth_cookie_only_trusts_forwarded_proto_from_trusted_proxy(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    trusted_proxies: str | None,
    expect_secure: bool,
) -> None:
    if trusted_proxies is not None:
        monkeypatch.setenv("EXPENSES_TRUSTED_PROXY_IPS", trusted_proxies)
    get_settings.cache_clear()

    setup = api_client.post(
        "/api/auth/setup",
        headers={"X-Forwarded-Proto": "https"},
        json=_credentials("bootstrap", "pw-12345"),
    )

    assert setup.status_code == 200
    assert ("Secure" in setup.headers.get("set-cookie", "")) is expect_secure


def test_oversized_bodies_are_refused_before_they_are_read(
    api_client: TestClient,
) -> None:
    read_chunks: list[int] = []

    def body(chunks: int):
        for index in range(chunks):
            read_chunks.append(index)
            yield b"x" * (256 * 1024)

    declared = api_client.post(
        "/api/auth/login",
        content=body(8),
        headers={
            "Content-Type": "application/json",
            "Content-Length": str(8 * 256 * 1024),
        },
    )
    assert declared.status_code == 413
    assert declared.json() == {"detail": "Request body is too large"}
    assert read_chunks == []

    # Without a Content-Length the body is counted as it arrives.
    chunked = api_client.post(
        "/api/auth/login",
        content=body(8),
        headers={"Content-Type": "application/json"},
    )
    assert chunked.status_code == 413
    assert chunked.json() == {"detail": "Request body is too large"}

    small = api_client.post("/api/auth/login", json=_credentials("admin", "pw"))
    assert small.status_code == 409


def test_body_cap_counts_a_body_sent_in_several_parts() -> None:
    parts = [
        {"type": "http.request", "body": b"x" * (600 * 1024), "more_body": True},
        {"type": "http.request", "body": b"x" * (600 * 1024), "more_body": False},
    ]
    received: list[int] = []

    async def receive():
        received.append(len(parts[len(received)]["body"]))
        return parts[len(received) - 1]

    async def app(scope, receive, send):
        await Request(scope, receive).body()

    scope = {"type": "http", "method": "POST", "path": "/api/ingest", "headers": []}
    with pytest.raises(HTTPException) as caught:
        asyncio.run(BodySizeLimitMiddleware(app)(scope, receive, None))
    assert caught.value.status_code == 413
    assert received == [600 * 1024, 600 * 1024]


def test_setup_and_signup_require_minimum_password_length(
    api_client: TestClient,
) -> None:
    weak_setup = api_client.post(
        "/api/auth/setup", json=_credentials("bootstrap", "short")
    )
    assert weak_setup.status_code == 422

    setup = api_client.post(
        "/api/auth/setup", json=_credentials("bootstrap", "pw-12345")
    )
    assert setup.status_code == 200
    api_client.cookies.clear()

    weak_signup = api_client.post(
        "/api/auth/signup", json=_credentials("member", "short")
    )
    assert weak_signup.status_code == 422


def test_login_throttles_repeated_failures(
    api_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXPENSES_AUTH_THROTTLE_MAX_FAILURES", "2")
    monkeypatch.setenv("EXPENSES_AUTH_THROTTLE_WINDOW_SECONDS", "60")
    get_settings.cache_clear()

    setup = api_client.post(
        "/api/auth/setup", json=_credentials("bootstrap", "pw-12345")
    )
    assert setup.status_code == 200
    api_client.cookies.clear()

    for _ in range(2):
        response = api_client.post(
            "/api/auth/login", json=_credentials("bootstrap", "wrong")
        )
        assert response.status_code == 401

    throttled = api_client.post(
        "/api/auth/login", json=_credentials("bootstrap", "wrong")
    )
    assert throttled.status_code == 429
