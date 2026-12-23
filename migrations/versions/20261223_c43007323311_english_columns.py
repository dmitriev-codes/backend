"""english columns

Revision ID: c43007323311
Revises: 3d26402444eb
Create Date: 2026-12-23 23:21:46.200003

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c43007323311"
down_revision: str | Sequence[str] | None = "3d26402444eb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("achievements", sa.Column("text_en", sa.Text(), nullable=True))
    op.add_column("achievements", sa.Column("title_en", sa.Text(), nullable=True))
    op.add_column("achievements", sa.Column("result_en", sa.Text(), nullable=True))
    op.add_column("board_lines", sa.Column("text_en", sa.Text(), nullable=True))
    op.add_column("board_lines", sa.Column("source_en", sa.Text(), nullable=True))
    op.add_column("contacts", sa.Column("label_en", sa.Text(), nullable=True))
    op.add_column("education", sa.Column("level_en", sa.Text(), nullable=True))
    op.add_column("education", sa.Column("institution_en", sa.Text(), nullable=True))
    op.add_column("education", sa.Column("city_en", sa.Text(), nullable=True))
    op.add_column("education", sa.Column("degree_en", sa.Text(), nullable=True))
    op.add_column("job_items", sa.Column("text_en", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("company_en", sa.Text(), nullable=True))
    op.add_column(
        "jobs", sa.Column("short_name_en", sa.String(length=12), nullable=True)
    )
    op.add_column("jobs", sa.Column("position_en", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("city_en", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("industry_en", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("project_en", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("extra_projects_en", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("technologies_en", sa.Text(), nullable=True))
    op.add_column("languages", sa.Column("name_en", sa.Text(), nullable=True))
    op.add_column("languages", sa.Column("level_en", sa.Text(), nullable=True))
    op.add_column("links", sa.Column("title_en", sa.Text(), nullable=True))
    op.add_column("profile", sa.Column("name_en", sa.Text(), nullable=True))
    op.add_column("profile", sa.Column("position_en", sa.Text(), nullable=True))
    op.add_column("profile", sa.Column("location_en", sa.Text(), nullable=True))
    op.add_column("profile", sa.Column("about_en", sa.Text(), nullable=True))
    op.add_column("skills", sa.Column("name_en", sa.Text(), nullable=True))
    op.add_column("skills", sa.Column("level_en", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_jobs_short_name_en_length"),
        "jobs",
        "char_length(short_name_en) <= 12",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f("ck_jobs_short_name_en_length"), "jobs", type_="check")
    op.drop_column("skills", "level_en")
    op.drop_column("skills", "name_en")
    op.drop_column("profile", "about_en")
    op.drop_column("profile", "location_en")
    op.drop_column("profile", "position_en")
    op.drop_column("profile", "name_en")
    op.drop_column("links", "title_en")
    op.drop_column("languages", "level_en")
    op.drop_column("languages", "name_en")
    op.drop_column("jobs", "technologies_en")
    op.drop_column("jobs", "extra_projects_en")
    op.drop_column("jobs", "project_en")
    op.drop_column("jobs", "industry_en")
    op.drop_column("jobs", "city_en")
    op.drop_column("jobs", "position_en")
    op.drop_column("jobs", "short_name_en")
    op.drop_column("jobs", "company_en")
    op.drop_column("job_items", "text_en")
    op.drop_column("education", "degree_en")
    op.drop_column("education", "city_en")
    op.drop_column("education", "institution_en")
    op.drop_column("education", "level_en")
    op.drop_column("contacts", "label_en")
    op.drop_column("board_lines", "source_en")
    op.drop_column("board_lines", "text_en")
    op.drop_column("achievements", "result_en")
    op.drop_column("achievements", "title_en")
    op.drop_column("achievements", "text_en")
