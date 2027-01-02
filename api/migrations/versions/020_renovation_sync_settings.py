"""Persist the renovation worker interval."""
from alembic import op
import sqlalchemy as sa

revision = 'web_020'
down_revision = 'web_019'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'renovation_sync_settings',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('interval_hours', sa.Integer(), server_default='24', nullable=False),
        sa.CheckConstraint('id = 1', name='renovation_sync_settings_singleton'),
        sa.CheckConstraint('interval_hours BETWEEN 1 AND 168', name='renovation_sync_interval_hours'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.execute(
        "INSERT INTO renovation_sync_settings (id, interval_hours) VALUES (1, 24)"
    )


def downgrade():
    op.drop_table('renovation_sync_settings')
