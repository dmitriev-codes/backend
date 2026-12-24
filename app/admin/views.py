import json
import logging
from typing import Any, ClassVar, cast

from redis.asyncio import Redis
from sqladmin import BaseView, Flash, ModelView, expose
from sqladmin.exceptions import ModelValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from wtforms import Field, Form  # type: ignore[import-untyped]
from wtforms.validators import StopValidation  # type: ignore[import-untyped]

from app.api.pdf import Dispatcher, queue_published
from app.content import (
    ContentValidationError,
    EmptyContentError,
    VersionNotFoundError,
    build_snapshot,
    publish,
    rollback,
    validate_record,
)
from app.content.validation import validate_short_name
from app.models import (
    Achievement,
    BoardLine,
    Contact,
    ContentVersion,
    Education,
    Job,
    JobItem,
    Language,
    Link,
    Profile,
    PublishedContent,
    Skill,
)
from app.settings import get_settings

logger = logging.getLogger(__name__)

CATEGORY = "Черновик"


class DraftView(ModelView):
    category = CATEGORY
    page_size = 50

    async def on_model_change(
        self,
        data: dict[str, Any],
        model: Any,
        is_created: bool,
        request: Request,
        session: Any = None,
    ) -> None:
        errors = validate_record(self.model, data)
        if errors:
            raise ModelValidationError(**errors)


class ProfileAdmin(DraftView, model=Profile):
    name = "Профиль"
    name_plural = "Профиль"
    can_create = False
    can_delete = False
    column_list: ClassVar[Any] = [Profile.name, Profile.position, Profile.nickname]
    column_labels: ClassVar[Any] = {
        Profile.name: "Имя",
        Profile.name_en: "Имя (EN)",
        Profile.position: "Должность",
        Profile.position_en: "Должность (EN)",
        Profile.nickname: "Ник",
        Profile.location: "Город",
        Profile.location_en: "Город (EN)",
        Profile.about: "Обо мне",
        Profile.about_en: "Обо мне (EN)",
        Profile.resume_updated_at: "Дата обновления резюме",
    }


class ContactAdmin(DraftView, model=Contact):
    name = "Контакт"
    name_plural = "Контакты"
    column_list: ClassVar[Any] = [Contact.kind, Contact.value, Contact.order]
    column_default_sort: ClassVar[Any] = [(Contact.order, False)]
    column_labels: ClassVar[Any] = {
        Contact.kind: "Вид",
        Contact.value: "Значение",
        Contact.url: "Ссылка",
        Contact.label: "Подпись",
        Contact.label_en: "Подпись (EN)",
        Contact.order: "Порядок",
    }


class LinkAdmin(DraftView, model=Link):
    name = "Ссылка"
    name_plural = "Соцсети"
    column_list: ClassVar[Any] = [Link.title, Link.url, Link.order]
    column_default_sort: ClassVar[Any] = [(Link.order, False)]
    column_labels: ClassVar[Any] = {
        Link.title: "Название",
        Link.title_en: "Название (EN)",
        Link.url: "Адрес",
        Link.order: "Порядок",
    }


def short_name_validator(form: Form, field: Field) -> None:
    """Сообщение о длине по-русски вместо стандартного из WTForms."""
    try:
        validate_short_name(field.data or "")
    except ContentValidationError as error:
        raise StopValidation(error.message) from error


def short_name_en_validator(form: Form, field: Field) -> None:
    if field.data:
        short_name_validator(form, field)


class JobAdmin(DraftView, model=Job):
    name = "Место работы"
    name_plural = "Места работы"
    column_list: ClassVar[Any] = [
        Job.company,
        Job.short_name,
        Job.start_date,
        Job.end_date,
        Job.order,
    ]
    column_default_sort: ClassVar[Any] = [(Job.order, False)]
    form_excluded_columns: ClassVar[Any] = [Job.items]
    form_args: ClassVar[Any] = {
        "short_name": {"validators": [short_name_validator]},
        "short_name_en": {"validators": [short_name_en_validator]},
    }
    column_labels: ClassVar[Any] = {
        Job.company: "Компания",
        Job.company_en: "Компания (EN)",
        Job.short_name: "Короткое название (до 12 знаков)",
        Job.short_name_en: "Короткое название (EN, до 12 знаков)",
        Job.position: "Должность",
        Job.position_en: "Должность (EN)",
        Job.start_date: "Начало",
        Job.end_date: "Окончание",
        Job.city: "Город",
        Job.city_en: "Город (EN)",
        Job.website: "Сайт",
        Job.industry: "Отрасль",
        Job.industry_en: "Отрасль (EN)",
        Job.project: "Проект",
        Job.project_en: "Проект (EN)",
        Job.extra_projects: "Другие проекты",
        Job.extra_projects_en: "Другие проекты (EN)",
        Job.technologies: "Технологии",
        Job.technologies_en: "Технологии (EN)",
        Job.order: "Порядок",
        Job.items: "Пункты",
    }


class JobItemAdmin(DraftView, model=JobItem):
    name = "Пункт места работы"
    name_plural = "Пункты мест работы"
    column_list: ClassVar[Any] = [JobItem.job, JobItem.order, JobItem.text]
    column_default_sort: ClassVar[Any] = [
        (JobItem.job_id, False),
        (JobItem.order, False),
    ]
    column_labels: ClassVar[Any] = {
        JobItem.job: "Место работы",
        JobItem.text: "Текст",
        JobItem.text_en: "Текст (EN)",
        JobItem.order: "Порядок",
    }


class SkillAdmin(DraftView, model=Skill):
    name = "Навык"
    name_plural = "Навыки"
    column_list: ClassVar[Any] = [Skill.name, Skill.level, Skill.order]
    column_default_sort: ClassVar[Any] = [(Skill.order, False)]
    column_labels: ClassVar[Any] = {
        Skill.name: "Навык",
        Skill.name_en: "Навык (EN)",
        Skill.level: "Уровень",
        Skill.level_en: "Уровень (EN)",
        Skill.order: "Порядок",
    }


class EducationAdmin(DraftView, model=Education):
    name = "Образование"
    name_plural = "Образование"
    column_list: ClassVar[Any] = [Education.institution, Education.year]
    column_default_sort: ClassVar[Any] = [(Education.order, False)]
    column_labels: ClassVar[Any] = {
        Education.level: "Уровень",
        Education.level_en: "Уровень (EN)",
        Education.institution: "Учебное заведение",
        Education.institution_en: "Учебное заведение (EN)",
        Education.city: "Город",
        Education.city_en: "Город (EN)",
        Education.degree: "Специальность",
        Education.degree_en: "Специальность (EN)",
        Education.year: "Год окончания",
        Education.order: "Порядок",
    }


class LanguageAdmin(DraftView, model=Language):
    name = "Язык"
    name_plural = "Языки"
    column_list: ClassVar[Any] = [Language.name, Language.level, Language.order]
    column_default_sort: ClassVar[Any] = [(Language.order, False)]
    column_labels: ClassVar[Any] = {
        Language.name: "Язык",
        Language.name_en: "Язык (EN)",
        Language.level: "Уровень",
        Language.level_en: "Уровень (EN)",
        Language.native: "Родной",
        Language.order: "Порядок",
    }


class AchievementAdmin(DraftView, model=Achievement):
    name = "Достижение"
    name_plural = "Достижения"
    column_list: ClassVar[Any] = [Achievement.title, Achievement.order]
    column_default_sort: ClassVar[Any] = [(Achievement.order, False)]
    column_labels: ClassVar[Any] = {
        Achievement.title: "Заголовок",
        Achievement.title_en: "Заголовок (EN)",
        Achievement.text: "Текст",
        Achievement.text_en: "Текст (EN)",
        Achievement.result: "Результат",
        Achievement.result_en: "Результат (EN)",
        Achievement.order: "Порядок",
    }


class BoardLineAdmin(DraftView, model=BoardLine):
    name = "Строка табло"
    name_plural = "Строки табло"
    column_list: ClassVar[Any] = [
        BoardLine.screen,
        BoardLine.order,
        BoardLine.enabled,
        BoardLine.text,
    ]
    column_default_sort: ClassVar[Any] = [
        (BoardLine.screen, False),
        (BoardLine.order, False),
    ]
    column_labels: ClassVar[Any] = {
        BoardLine.text: "Текст",
        BoardLine.text_en: "Текст (EN)",
        BoardLine.source: "Подпись-источник",
        BoardLine.source_en: "Подпись-источник (EN)",
        BoardLine.screen: "Экран",
        BoardLine.job: "Место работы",
        BoardLine.order: "Порядок",
        BoardLine.enabled: "Включена",
    }


def to_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


class PublicationView(BaseView):
    name = "Публикация и история"
    icon = "fa-solid fa-upload"

    def session(self) -> AsyncSession:
        session: AsyncSession = self._admin_ref.session_maker()
        return session

    def redis(self) -> Redis:
        redis: Redis = self._admin_ref.app.state.redis
        return redis

    def back(self, request: Request) -> Response:
        return RedirectResponse(request.url_for("admin:view-publication"), 303)

    @expose("/publication", identity="publication")
    async def index(self, request: Request) -> Response:
        async with self.session() as session:
            versions = (
                await session.scalars(
                    select(ContentVersion).order_by(ContentVersion.number.desc())
                )
            ).all()
            current_id = await session.scalar(select(PublishedContent.version_id))
        return await self.templates.TemplateResponse(
            request,
            "publication.html",
            {"title": self.name, "versions": versions, "current_id": current_id},
        )

    @expose("/publication/preview", identity="publication-preview")
    async def preview(self, request: Request) -> Response:
        async with self.session() as session:
            try:
                snapshot = await build_snapshot(session)
            except EmptyContentError as error:
                Flash.error(request, str(error))
                return self.back(request)
        return await self.templates.TemplateResponse(
            request,
            "snapshot.html",
            {
                "title": "Предпросмотр черновика",
                "heading": "Так будет выглядеть содержимое после публикации",
                "snapshot": to_json(snapshot),
            },
        )

    @expose("/publication/versions/{version_id:int}", identity="publication-version")
    async def version(self, request: Request) -> Response:
        async with self.session() as session:
            version = await session.get(
                ContentVersion, request.path_params["version_id"]
            )
        if version is None:
            return self.back(request)
        return await self.templates.TemplateResponse(
            request,
            "snapshot.html",
            {
                "title": str(version),
                "heading": f"{version} от {version.created_at:%Y-%m-%d %H:%M}",
                "snapshot": to_json(version.payload),
            },
        )

    @expose("/publication/publish", methods=["POST"], identity="publication-publish")
    async def publish_draft(self, request: Request) -> Response:
        form = await request.form()
        comment = form.get("comment")
        async with self.session() as session:
            try:
                version = await publish(
                    session,
                    self.redis(),
                    comment=comment if isinstance(comment, str) and comment else None,
                    author=request.session.get("user_id"),
                )
            except (ContentValidationError, EmptyContentError) as error:
                Flash.error(request, f"Не опубликовано: {error}")
            else:
                Flash.success(request, f"Опубликована {version}")
                await self.queue_pdf()
        return self.back(request)

    def dispatcher(self) -> Dispatcher | None:
        if get_settings().celery_broker_url is None:
            return None
        return Dispatcher()

    async def queue_pdf(self) -> None:
        """Собрать PDF новой версии заранее, чтобы /resume.pdf отвечал сразу."""
        dispatcher = self.dispatcher()
        if dispatcher is None:
            logger.warning("pdf prebuild skipped: CELERY_BROKER_URL is not set")
            return
        try:
            sessionmaker = cast(
                async_sessionmaker[AsyncSession], self._admin_ref.session_maker
            )
            await queue_published(sessionmaker, self.redis(), dispatcher)
        except Exception:
            logger.exception("pdf prebuild was not queued")

    @expose(
        "/publication/rollback/{version_id:int}",
        methods=["POST"],
        identity="publication-rollback",
    )
    async def rollback_version(self, request: Request) -> Response:
        async with self.session() as session:
            try:
                version = await rollback(
                    session, self.redis(), request.path_params["version_id"]
                )
            except VersionNotFoundError as error:
                Flash.error(request, str(error))
            else:
                Flash.success(request, f"На сайте снова {version}")
        return self.back(request)


VIEWS: list[type[ModelView] | type[BaseView]] = [
    ProfileAdmin,
    ContactAdmin,
    LinkAdmin,
    JobAdmin,
    JobItemAdmin,
    SkillAdmin,
    EducationAdmin,
    LanguageAdmin,
    AchievementAdmin,
    BoardLineAdmin,
    PublicationView,
]
