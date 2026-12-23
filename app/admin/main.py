from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from redis.asyncio import Redis
from sqladmin import Admin
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from app.admin.auth import AdminAuth
from app.admin.views import VIEWS
from app.db import create_engine, create_sessionmaker
from app.settings import Settings, get_settings

TEMPLATES = Path(__file__).parent / "templates"
SECRET_KEY_MIN_LENGTH = 32


async def health(request: Request) -> Response:
    return JSONResponse({"status": "ok"})


async def not_configured(request: Request) -> Response:
    return PlainTextResponse("Вход в админку не настроен", status_code=503)


def create_app(settings: Settings | None = None) -> Starlette:
    settings = settings or get_settings()
    username = settings.admin_username
    password_hash = settings.admin_password_hash
    secret_key = settings.admin_secret_key
    routes = [Route("/health", health)]
    if not (
        username
        and password_hash
        and password_hash.get_secret_value()
        and secret_key
        and len(secret_key.get_secret_value()) >= SECRET_KEY_MIN_LENGTH
    ):
        routes.append(
            Route("/admin{rest:path}", not_configured, methods=["GET", "POST"])
        )
        return Starlette(routes=routes)

    engine = create_engine(settings)
    redis = Redis.from_url(
        str(settings.redis_url), socket_connect_timeout=2, socket_timeout=2
    )

    @asynccontextmanager
    async def lifespan(application: Starlette) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await redis.aclose()
            await engine.dispose()

    application = Starlette(routes=routes, lifespan=lifespan)
    application.state.redis = redis
    admin = Admin(
        application,
        session_maker=create_sessionmaker(engine),
        title="Данил Дмитриев",
        templates_dir=str(TEMPLATES),
        authentication_backend=AdminAuth(
            secret_key=secret_key.get_secret_value(),
            username=username,
            password_hash=password_hash.get_secret_value(),
        ),
    )
    for view in VIEWS:
        admin.add_view(view)
    return application


app = create_app()
