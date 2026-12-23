import enum
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

SHORT_NAME_MAX_LENGTH = 12


class Profile(Base):
    """Единственная строка с общими данными резюме (id всегда 1)."""

    __tablename__ = "profile"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    name: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str | None] = mapped_column(Text)
    position: Mapped[str] = mapped_column(String(200))
    position_en: Mapped[str | None] = mapped_column(Text)
    nickname: Mapped[str] = mapped_column(String(100))
    location: Mapped[str] = mapped_column(Text, default="")
    location_en: Mapped[str | None] = mapped_column(Text)
    about: Mapped[str] = mapped_column(Text, default="")
    about_en: Mapped[str | None] = mapped_column(Text)
    resume_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    def __str__(self) -> str:
        return self.name


class ContactKind(enum.StrEnum):
    telegram = "telegram"
    email = "email"


class Contact(Base):
    __tablename__ = "contacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[ContactKind] = mapped_column(
        Enum(ContactKind, name="contact_kind", native_enum=False, length=20)
    )
    value: Mapped[str] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(String(500))
    label: Mapped[str | None] = mapped_column(String(200))
    label_en: Mapped[str | None] = mapped_column(Text)
    order: Mapped[int] = mapped_column(Integer, default=0)

    def __str__(self) -> str:
        return self.value


class Link(Base):
    __tablename__ = "links"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(100))
    title_en: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str] = mapped_column(String(500))
    order: Mapped[int] = mapped_column(Integer, default=0)

    def __str__(self) -> str:
        return self.title


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            f"char_length(short_name) <= {SHORT_NAME_MAX_LENGTH}",
            name="short_name_length",
        ),
        CheckConstraint(
            f"char_length(short_name_en) <= {SHORT_NAME_MAX_LENGTH}",
            name="short_name_en_length",
        ),
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date", name="dates_order"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company: Mapped[str] = mapped_column(String(300))
    company_en: Mapped[str | None] = mapped_column(Text)
    short_name: Mapped[str] = mapped_column(String(SHORT_NAME_MAX_LENGTH))
    short_name_en: Mapped[str | None] = mapped_column(String(SHORT_NAME_MAX_LENGTH))
    position: Mapped[str] = mapped_column(String(200))
    position_en: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    city: Mapped[str] = mapped_column(String(200), default="")
    city_en: Mapped[str | None] = mapped_column(Text)
    website: Mapped[str | None] = mapped_column(String(300))
    industry: Mapped[str | None] = mapped_column(Text)
    industry_en: Mapped[str | None] = mapped_column(Text)
    project: Mapped[str] = mapped_column(Text, default="")
    project_en: Mapped[str | None] = mapped_column(Text)
    extra_projects: Mapped[str | None] = mapped_column(Text)
    extra_projects_en: Mapped[str | None] = mapped_column(Text)
    technologies: Mapped[str] = mapped_column(Text, default="")
    technologies_en: Mapped[str | None] = mapped_column(Text)
    order: Mapped[int] = mapped_column(Integer, default=0)

    items: Mapped[list["JobItem"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="(JobItem.order, JobItem.id)",
    )

    def __str__(self) -> str:
        return self.company


class JobItem(Base):
    """Пункт блока «Обязанности и достижения»."""

    __tablename__ = "job_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), index=True
    )
    text: Mapped[str] = mapped_column(Text)
    text_en: Mapped[str | None] = mapped_column(Text)
    order: Mapped[int] = mapped_column(Integer, default=0)

    job: Mapped[Job] = relationship(back_populates="items")

    def __str__(self) -> str:
        return self.text


class Skill(Base):
    __tablename__ = "skills"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    name_en: Mapped[str | None] = mapped_column(Text)
    level: Mapped[str] = mapped_column(String(100), default="")
    level_en: Mapped[str | None] = mapped_column(Text)
    order: Mapped[int] = mapped_column(Integer, default=0)

    def __str__(self) -> str:
        return self.name


class Education(Base):
    __tablename__ = "education"

    id: Mapped[int] = mapped_column(primary_key=True)
    level: Mapped[str] = mapped_column(String(100))
    level_en: Mapped[str | None] = mapped_column(Text)
    institution: Mapped[str] = mapped_column(String(300))
    institution_en: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str] = mapped_column(String(200), default="")
    city_en: Mapped[str | None] = mapped_column(Text)
    degree: Mapped[str] = mapped_column(String(200), default="")
    degree_en: Mapped[str | None] = mapped_column(Text)
    year: Mapped[int | None] = mapped_column(Integer)
    order: Mapped[int] = mapped_column(Integer, default=0)

    def __str__(self) -> str:
        return self.institution


class Language(Base):
    __tablename__ = "languages"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    name_en: Mapped[str | None] = mapped_column(Text)
    level: Mapped[str] = mapped_column(String(100))
    level_en: Mapped[str | None] = mapped_column(Text)
    native: Mapped[bool] = mapped_column(default=False)
    order: Mapped[int] = mapped_column(Integer, default=0)

    def __str__(self) -> str:
        return self.name


class Achievement(Base):
    __tablename__ = "achievements"

    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    text_en: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(200), default="")
    title_en: Mapped[str | None] = mapped_column(Text)
    result: Mapped[str] = mapped_column(String(200), default="")
    result_en: Mapped[str | None] = mapped_column(Text)
    order: Mapped[int] = mapped_column(Integer, default=0)

    def __str__(self) -> str:
        return self.text


class BoardScreen(enum.StrEnum):
    home = "home"
    experience = "experience"


class BoardLine(Base):
    """Строка табло: пункт резюме, который показывается крупным текстом."""

    __tablename__ = "board_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    text_en: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(200), default="")
    source_en: Mapped[str | None] = mapped_column(Text)
    screen: Mapped[BoardScreen] = mapped_column(
        Enum(BoardScreen, name="board_screen", native_enum=False, length=20)
    )
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    order: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(default=True)

    job: Mapped[Job | None] = relationship()

    def __str__(self) -> str:
        return self.text
