"""Distinguish map colour estimates from explicit source assertions."""
from alembic import op
import sqlalchemy as sa

revision = 'web_018'
down_revision = 'web_017'
branch_labels = None
depends_on = None


def upgrade():
    for table in ('renovation_buildings', 'renovation_history'):
        op.add_column(table, sa.Column('status_is_inferred', sa.Boolean, nullable=False, server_default=sa.false()))
    op.drop_constraint('renovation_status', 'renovation_buildings', type_='check')
    op.create_check_constraint('renovation_status', 'renovation_buildings',
                               "status IN ('unknown','planned','in_progress','completed')")


def downgrade():
    # Refuse a lossy downgrade while unknown statuses are stored.
    op.drop_constraint('renovation_status', 'renovation_buildings', type_='check')
    op.create_check_constraint('renovation_status', 'renovation_buildings',
                               "status IN ('planned','in_progress','completed')")
    for table in ('renovation_history', 'renovation_buildings'):
        op.drop_column(table, 'status_is_inferred')
