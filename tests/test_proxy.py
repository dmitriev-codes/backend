import pytest
from fastapi.testclient import TestClient
from uvicorn import Config

from app.main import create_app
from app.settings import get_settings


@pytest.mark.parametrize("prefix", ["/api", ""])
@pytest.mark.parametrize(
    "client_address,scheme",
    [("172.20.0.2", "https"), ("198.51.100.10", "http")],
)
def test_https_proxy_with_root_path(
    monkeypatch: pytest.MonkeyPatch, prefix: str, client_address: str, scheme: str
) -> None:
    monkeypatch.setenv("ROOT_PATH", "/api")
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "172.20.0.2")
    get_settings.cache_clear()
    try:
        config = Config(create_app(), log_config=None)
        config.load()
        client = TestClient(
            config.loaded_app,
            base_url="http://example.org",
            client=(client_address, 12345),
        )
        headers = {"X-Forwarded-Proto": "https"}
        response = client.get(
            f"{prefix}/docs/", headers=headers, follow_redirects=False
        )
        assert response.status_code == 307
        assert response.headers["location"] == f"{scheme}://example.org/api/docs"

        docs = client.get(f"{prefix}/docs", headers=headers)
        assert docs.status_code == 200
        assert "url: '/api/openapi.json'" in docs.text
        schema = client.get(f"{prefix}/openapi.json")
        assert schema.status_code == 200
        assert schema.json()["servers"] == [{"url": "/api"}]
    finally:
        get_settings.cache_clear()
