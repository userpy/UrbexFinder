"""Store the renovation worker interval in minutes."""
from alembic import op
import sqlalchemy as sa

revision = 'web_021'
down_revision = 'web_020'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'renovation_sync_settings',
        sa.Column('interval_minutes', sa.Integer(), nullable=True),
    )
    op.execute(
        'UPDATE renovation_sync_settings SET interval_minutes = interval_hours * 60'
    )
    op.alter_column(
        'renovation_sync_settings',
        'interval_minutes',
        existing_type=sa.Integer(),
        nullable=False,
        server_default='1440',
    )
    op.drop_constraint(
        'renovation_sync_interval_hours',
        'renovation_sync_settings',
        type_='check',
    )
    op.drop_column('renovation_sync_settings', 'interval_hours')
    op.create_check_constraint(
        'renovation_sync_interval_minutes',
        'renovation_sync_settings',
        'interval_minutes BETWEEN 1 AND 10080',
    )


def downgrade():
    op.add_column(
        'renovation_sync_settings',
        sa.Column('interval_hours', sa.Integer(), nullable=True),
    )
    op.execute(
        'UPDATE renovation_sync_settings '
        'SET interval_hours = GREATEST(1, CEIL(interval_minutes / 60.0))'
    )
    op.alter_column(
        'renovation_sync_settings',
        'interval_hours',
        existing_type=sa.Integer(),
        nullable=False,
        server_default='24',
    )
    op.drop_constraint(
        'renovation_sync_interval_minutes',
        'renovation_sync_settings',
        type_='check',
    )
    op.drop_column('renovation_sync_settings', 'interval_minutes')
    op.create_check_constraint(
        'renovation_sync_interval_hours',
        'renovation_sync_settings',
        'interval_hours BETWEEN 1 AND 168',
    )
