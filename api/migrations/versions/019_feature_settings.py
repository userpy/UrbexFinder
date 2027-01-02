"""Persistent site-wide switches for optional features."""
from alembic import op
import sqlalchemy as sa

revision = 'web_019'
down_revision = 'web_018'
branch_labels = None
depends_on = None


def upgrade():
    table = op.create_table(
        'web_feature_settings',
        sa.Column('key', sa.String(80), primary_key=True),
        sa.Column('enabled', sa.Boolean, nullable=False),
    )
    op.bulk_insert(table, [{'key': 'renovation', 'enabled': True}])


def downgrade():
    op.drop_table('web_feature_settings')
