import io
import sys

import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient

from app.admin import hash_password as hash_password_cli
from app.admin.auth import hash_password, verify_password
from app.admin.main import create_app
from app.main import app as public_app
from app.settings import Settings

from .conftest import PASSWORD, USERNAME


def test_password_hash_roundtrip() -> None:
    encoded = hash_password("secret", iterations=1000)
    assert encoded.startswith("pbkdf2_sha256:1000:")
    assert "$" not in encoded
    assert verify_password("secret", encoded)
    assert not verify_password("Secret", encoded)
    assert hash_password("secret", iterations=1000) != encoded


@pytest.mark.parametrize(
    "encoded",
    ["", "plain-password", "md5:1:AAAA:AAAA", "pbkdf2_sha256:x:AAAA:AAAA"],
)
def test_malformed_hash_never_matches(encoded: str) -> None:
    assert not verify_password("plain-password", encoded)


def test_hash_password_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("from stdin\n"))
    hash_password_cli.main()
    assert verify_password("from stdin", capsys.readouterr().out.strip())


def test_hash_password_command_rejects_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n"))
    with pytest.raises(SystemExit):
        hash_password_cli.main()


def test_public_app_has_no_admin() -> None:
    client = TestClient(public_app)
    assert client.get("/admin").status_code == 404
    assert client.get("/admin/login").status_code == 404


@pytest.mark.parametrize(
    "missing", ["admin_username", "admin_password_hash", "admin_secret_key"]
)
@pytest.mark.parametrize("empty", [None, ""])
def test_login_impossible_without_settings(
    settings: Settings, missing: str, empty: str | None
) -> None:
    value = empty if missing == "admin_username" or empty is None else SecretStr("")
    client = TestClient(create_app(settings.model_copy(update={missing: value})))
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/admin/").status_code == 503
    response = client.post(
        "/admin/login", data={"username": USERNAME, "password": PASSWORD}
    )
    assert response.status_code == 503
    assert "set-cookie" not in response.headers


def test_short_secret_key_disables_login(settings: Settings) -> None:
    weak = settings.model_copy(update={"admin_secret_key": SecretStr("x" * 31)})
    assert TestClient(create_app(weak)).get("/admin/").status_code == 503


def test_health_and_statics(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/admin/statics/css/main.css").status_code == 200


def test_pages_require_login(client: TestClient) -> None:
    for path in ("/admin/", "/admin/job/list", "/admin/publication"):
        response = client.get(path)
        assert response.status_code == 302
        assert response.headers["location"].endswith("/admin/login")


def test_login_success_and_logout(client: TestClient) -> None:
    response = client.post(
        "/admin/login", data={"username": USERNAME, "password": PASSWORD}
    )
    assert response.status_code == 302
    cookie = response.headers["set-cookie"].lower()
    assert "admin_session=" in cookie
    assert "samesite=strict" in cookie
    assert "httponly" in cookie
    assert client.get("/admin/job/list").status_code == 200

    assert client.get("/admin/logout").status_code == 302
    assert client.get("/admin/job/list").status_code == 302


@pytest.mark.parametrize(
    "username,password",
    [(USERNAME, "wrong"), ("admin", PASSWORD), ("", ""), (USERNAME, "")],
)
def test_login_failure(client: TestClient, username: str, password: str) -> None:
    response = client.post(
        "/admin/login", data={"username": username, "password": password}
    )
    assert response.status_code == 400
    assert client.get("/admin/job/list").status_code == 302
