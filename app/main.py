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
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.settings import get_settings


@dataclass
class Services:
    database: AsyncEngine
    redis: Redis


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    database = create_async_engine(
        str(settings.database_url),
        connect_args={"timeout": 2, "command_timeout": 2},
        pool_timeout=2,
    )
    redis = Redis.from_url(
        str(settings.redis_url), socket_connect_timeout=2, socket_timeout=2
    )
    application.state.services = Services(database=database, redis=redis)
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


def create_app() -> FastAPI:
    return FastAPI(
        title="Сайт-визитка",
        lifespan=lifespan,
        root_path=get_settings().root_path,
    )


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
