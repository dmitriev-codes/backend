"""cv updated at

Revision ID: 5b0e9c2d7f41
Revises: a46be6e3be51
Create Date: 2026-12-24 18:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5b0e9c2d7f41"
down_revision: str | Sequence[str] | None = "a46be6e3be51"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "resume_updated_at"
NEW = "cv_updated_at"


def rename_in_versions(old: str, new: str) -> None:
    # Опубликованные снимки хранят то же поле в profile: без этого старые версии
    # и откат на них отдавали бы дату под прежним именем.
    op.execute(
        f"""
        UPDATE content_versions
        SET payload = jsonb_set(
            payload #- '{{profile,{old}}}',
            '{{profile,{new}}}',
            payload -> 'profile' -> '{old}'
        )
        WHERE payload -> 'profile' ? '{old}'
        """
    )


def upgrade() -> None:
    op.alter_column("profile", OLD, new_column_name=NEW)
    rename_in_versions(OLD, NEW)


def downgrade() -> None:
    rename_in_versions(NEW, OLD)
    op.alter_column("profile", NEW, new_column_name=OLD)
