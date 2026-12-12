"""Support the three-letter Basaa code in translation history."""

from alembic import context, op
import sqlalchemy as sa

revision = "0004_history_bas_language"
down_revision = "0003_add_bassa_normalized"
branch_labels = None
depends_on = None


def _resize(old, new):
    # Direct ALTER on MySQL/MariaDB; table copy only on SQLite.
    with op.batch_alter_table("translation_history") as batch:
        batch.alter_column(
            "source_language", existing_type=sa.String(old),
            type_=sa.String(new), existing_nullable=False,
        )


def upgrade():
    _resize(2, 3)


def downgrade():
    # Never allow MySQL to truncate "bas" to "ba" on downgrade.
    if context.is_offline_mode():
        raise RuntimeError("Downgrade requires a live check for three-letter language codes.")
    history = sa.table("translation_history", sa.column("source_language", sa.String))
    long_code = sa.select(history.c.source_language).where(
        sa.func.length(history.c.source_language) > 2
    ).limit(1)
    if op.get_bind().execute(long_code).first() is not None:
        raise RuntimeError("Cannot narrow source_language while three-letter codes exist.")
    _resize(3, 2)
