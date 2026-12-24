from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Request, Response
from pydantic import BaseModel
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.content import router as content_router
from app.api.pdf import router as pdf_router
from app.api.resume import moved_router
from app.api.resume import router as resume_router
from app.db import create_engine, create_sessionmaker
from app.settings import get_settings


@dataclass
class Services:
    database: AsyncEngine
    redis: Redis
    sessionmaker: async_sessionmaker[AsyncSession]


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    database = create_engine(settings)
    redis = Redis.from_url(
        str(settings.redis_url), socket_connect_timeout=2, socket_timeout=2
    )
    application.state.services = Services(
        database=database, redis=redis, sessionmaker=create_sessionmaker(database)
    )
    try:
        yield
    finally:
        await redis.aclose()
        await database.dispose()


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


class ServiceHealth(BaseModel):
    postgres: Literal["ok", "unavailable"]
    redis: Literal["ok", "unavailable"]


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    services: ServiceHealth


class PrefixStrippedPath:
    """Restore the root path that the reverse proxy removed from the request path."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        root_path = scope.get("root_path", "")
        if scope["type"] in ("http", "websocket") and root_path:
            path = scope["path"]
            if path != root_path and not path.startswith(f"{root_path}/"):
                scope = {**scope, "path": root_path + path}
        await self.app(scope, receive, send)


def create_app() -> FastAPI:
    application = FastAPI(
        title="Данил Дмитриев",
        lifespan=lifespan,
        root_path=get_settings().root_path,
    )
    application.add_middleware(PrefixStrippedPath)
    application.include_router(content_router)
    application.include_router(resume_router)
    application.include_router(pdf_router)
    application.include_router(moved_router)
    return application


app = create_app()


@app.get("/health", response_model=Health, responses={503: {"model": Health}})
async def health(
    response: Response, services: Annotated[Services, Depends(get_services)]
) -> Health:
    result = ServiceHealth(postgres="ok", redis="ok")
    try:
        async with services.database.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError, TimeoutError):
        result.postgres = "unavailable"
    try:
        await services.redis.ping()
    except (RedisError, OSError, TimeoutError):
        result.redis = "unavailable"
    available = result.postgres == "ok" and result.redis == "ok"
    if not available:
        response.status_code = 503
    return Health(status="ok" if available else "unavailable", services=result)
