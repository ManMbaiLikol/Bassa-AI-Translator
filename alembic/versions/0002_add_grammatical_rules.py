"""add_grammatical_rules

Revision ID: 0002_add_grammatical_rules
Revises: 0001_create_full_schema
Create Date: 2026-05-06
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa

revision: str = '0002_add_grammatical_rules'
down_revision: Union[str, Sequence[str], None] = '0001_create_full_schema'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'grammatical_rules',
        sa.Column('id',              sa.Integer(),   primary_key=True, autoincrement=True),
        sa.Column('rule_name',       sa.String(255), nullable=False),
        sa.Column('source_language', sa.String(2),   nullable=False),
        sa.Column('pattern',         sa.Text(),      nullable=False),
        sa.Column('transformation',  sa.Text(),      nullable=False),
        sa.Column('priority',        sa.Integer(),   nullable=True, server_default=sa.text('0')),
        sa.Column('is_active',       sa.Boolean(),   nullable=True, server_default=sa.text('1')),
        sa.Column('created_at',      sa.DateTime(),  server_default=sa.text('NOW()')),
        if_not_exists=True,
    )
    # 0001 crée déjà la table et cet index dans la chaîne actuelle.
    # Une base préexistante peut avoir été marquée sur une ancienne 0001.
    if not context.is_offline_mode():
        indexes = sa.inspect(op.get_bind()).get_indexes('grammatical_rules')
        if not any(item['name'] == 'ix_grammatical_rules_id' for item in indexes):
            op.create_index('ix_grammatical_rules_id', 'grammatical_rules', ['id'], unique=False)


def downgrade() -> None:
    # La table fait partie du schéma 0001. Ne pas effacer les règles au retour.
    pass
