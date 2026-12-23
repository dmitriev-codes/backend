"""Воркер Celery: сборка PDF резюме.

Запуск: ``celery -A app.worker worker -l info --concurrency 2``.
Брокер — RabbitMQ из CELERY_BROKER_URL, результаты задач не хранятся:
состояние сборки лежит в Redis (app.resume.pdf_builds).
"""

import asyncio
import logging
from typing import Any

from celery import Celery
from redis import Redis as SyncRedis
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.content import load_published
from app.content.i18n import Lang, localize
from app.db import create_sessionmaker
from app.resume import pdf, pdf_builds
from app.resume.storage import Storage, StorageUnavailableError, object_key
from app.settings import Settings, get_settings

logger = logging.getLogger(__name__)

TASK_NAME = "resume.build_pdf"


def create_celery(settings: Settings) -> Celery:
    broker = settings.celery_broker_url
    application = Celery("site", broker=broker.get_secret_value() if broker else None)
    application.conf.update(
        task_ignore_result=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=True,
        broker_connection_timeout=3,
        task_time_limit=120,
    )
    return application


celery = create_celery(get_settings())


async def _published(settings: Settings) -> dict[str, Any] | None:
    engine = create_async_engine(str(settings.database_url), poolclass=NullPool)
    try:
        async with create_sessionmaker(engine)() as session:
            return await load_published(session)
    finally:
        await engine.dispose()


def run_build(
    job_id: str,
    lang: Lang,
    *,
    redis: SyncRedis,
    storage: Storage,
    settings: Settings,
) -> dict[str, Any] | None:
    """Собрать PDF для записанной сборки; возвращает итоговую запись."""
    ttl = settings.pdf_job_ttl
    build = pdf_builds.sync_load(redis, job_id)
    if build is None:
        logger.warning("pdf build %s expired before start", job_id)
        return None
    build = pdf_builds.advance(build, "worker_started", state="running")
    pdf_builds.sync_save(redis, build, ttl)
    try:
        published = asyncio.run(_published(settings))
        if published is None or published["version"] != build["version"]:
            build = pdf_builds.fail(build, "version_changed")
            pdf_builds.sync_save(redis, build, ttl)
            return build
        build = pdf_builds.advance(build, "data_loaded")
        pdf_builds.sync_save(redis, build, ttl)
        content = localize(published, lang)["content"]
        data = pdf.render(content, lang, str(settings.site_url).rstrip("/"))
        storage.put(object_key(build["version"], lang), data)
    except Exception:
        logger.exception("pdf build %s failed", job_id)
        build = pdf_builds.fail(build, "build_failed")
        pdf_builds.sync_save(redis, build, ttl)
        return build
    build = pdf_builds.advance(build, "file_ready")
    pdf_builds.sync_save(redis, build, ttl)
    return build


@celery.task(name=TASK_NAME)
def build_pdf(job_id: str, lang: Lang) -> None:
    settings = get_settings()
    redis = SyncRedis.from_url(str(settings.redis_url), socket_timeout=5)
    try:
        try:
            storage = Storage.from_settings(settings)
        except StorageUnavailableError:
            logger.exception("pdf storage is not configured")
            build = pdf_builds.sync_load(redis, job_id)
            if build is not None:
                pdf_builds.sync_save(
                    redis, pdf_builds.fail(build, "build_failed"), settings.pdf_job_ttl
                )
            return
        run_build(job_id, lang, redis=redis, storage=storage, settings=settings)
    finally:
        redis.close()
