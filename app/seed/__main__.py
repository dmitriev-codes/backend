import asyncio

from redis.asyncio import Redis

from app.db import create_engine, create_sessionmaker
from app.seed import load
from app.settings import get_settings


async def main() -> None:
    settings = get_settings()
    engine = create_engine(settings)
    redis = Redis.from_url(str(settings.redis_url))
    try:
        async with create_sessionmaker(engine)() as session:
            version = await load(session, redis)
    finally:
        await redis.aclose()
        await engine.dispose()
    if version is None:
        print("Данные уже загружены, ничего не изменено")
    else:
        print(f"Данные загружены, опубликована версия {version.number}")


if __name__ == "__main__":
    asyncio.run(main())
