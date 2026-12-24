import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import get_settings


@pytest.mark.parametrize("root_path", ["/api", ""])
@pytest.mark.parametrize(
    "method,old,new",
    [
        ("GET", "/resume.json?lang=en", "/cv.json?lang=en"),
        ("GET", "/resume.txt", "/cv.txt"),
        ("GET", "/resume.pdf?lang=ru", "/cv.pdf?lang=ru"),
        ("POST", "/resume/pdf?lang=en", "/cv/pdf?lang=en"),
        ("GET", "/resume/pdf/" + "a" * 32, "/cv/pdf/" + "a" * 32),
        ("GET", "/resume/files/3/en.pdf", "/cv/files/3/en.pdf"),
    ],
)
def test_old_resume_addresses_move_to_cv(
    monkeypatch: pytest.MonkeyPatch, root_path: str, method: str, old: str, new: str
) -> None:
    monkeypatch.setenv("ROOT_PATH", root_path)
    get_settings.cache_clear()
    try:
        client = TestClient(create_app())
        response = client.request(method, root_path + old, follow_redirects=False)
        assert response.status_code == 308
        assert response.headers["location"] == root_path + new
    finally:
        get_settings.cache_clear()
