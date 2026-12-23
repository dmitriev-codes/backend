import base64
import hashlib
import hmac
import secrets

from sqladmin.authentication import AuthenticationBackend
from starlette.requests import Request

ALGORITHM = "pbkdf2_sha256"
ITERATIONS = 600_000


def hash_password(password: str, *, iterations: int = ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return ":".join(
        (
            ALGORITHM,
            str(iterations),
            base64.b64encode(salt).decode(),
            base64.b64encode(digest).decode(),
        )
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt, expected = encoded.split(":")
        if algorithm != ALGORITHM:
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), base64.b64decode(salt), int(iterations)
        )
        return hmac.compare_digest(digest, base64.b64decode(expected))
    except ValueError:
        return False


class AdminAuth(AuthenticationBackend):
    def __init__(self, secret_key: str, username: str, password_hash: str) -> None:
        super().__init__(
            secret_key=secret_key,
            session_cookie="admin_session",
            max_age=8 * 60 * 60,
            same_site="strict",
        )
        self.username = username
        self.password_hash = password_hash

    async def login(self, request: Request) -> bool:
        form = await request.form()
        username = form.get("username")
        password = form.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            return False
        valid_username = hmac.compare_digest(username.encode(), self.username.encode())
        valid_password = verify_password(password, self.password_hash)
        if not (valid_username and valid_password):
            return False
        request.session.clear()
        request.session["user_id"] = self.username
        return True

    async def logout(self, request: Request) -> bool:
        request.session.clear()
        return True

    async def authenticate(self, request: Request) -> bool:
        return request.session.get("user_id") == self.username
