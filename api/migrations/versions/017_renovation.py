"""Independent renovation catalog, source identities and immutable status history."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = 'web_017'
down_revision = 'web_016'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('CREATE EXTENSION IF NOT EXISTS postgis')
    op.create_table('renovation_buildings',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('address', sa.Text, nullable=False),
        sa.Column('normalized_address', sa.Text, nullable=False, unique=True),
        sa.Column('latitude', sa.Float, nullable=False),
        sa.Column('longitude', sa.Float, nullable=False),
        sa.Column('district', sa.String(100), nullable=False),
        sa.Column('area', sa.String(150), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('planned_period', sa.String(150)),
        sa.Column('completed_at', sa.Date),
        sa.Column('demolished', sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column('source', sa.String(80), nullable=False),
        sa.Column('source_url', sa.Text, nullable=False),
        sa.Column('original_url', sa.Text, nullable=False),
        sa.Column('evidence', sa.Text, nullable=False),
        sa.Column('coordinates_source_url', sa.Text, nullable=False),
        sa.Column('source_verified_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_checked_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('planned','in_progress','completed')", name='renovation_status'),
        sa.CheckConstraint('latitude BETWEEN 54.9 AND 56.5 AND longitude BETWEEN 36.7 AND 38.3', name='renovation_moscow_coordinates'),
        sa.CheckConstraint("completed_at IS NULL OR status = 'completed'", name='renovation_completion'),
        sa.CheckConstraint("NOT demolished OR status = 'completed'", name='renovation_demolition'),
    )
    op.execute('ALTER TABLE renovation_buildings ADD COLUMN location geometry(Point,4326) GENERATED ALWAYS AS (ST_SetSRID(ST_MakePoint(longitude,latitude),4326)) STORED')
    op.create_index('ix_renovation_location', 'renovation_buildings', ['location'], postgresql_using='gist')
    op.create_index('ix_renovation_filters', 'renovation_buildings', ['demolished', 'status', 'district', 'area'])
    op.create_table('renovation_source_records',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('building_id', sa.Integer, sa.ForeignKey('renovation_buildings.id'), nullable=False),
        sa.Column('source', sa.String(80), nullable=False),
        sa.Column('source_id', sa.String(150), nullable=False),
        sa.Column('source_verified_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_checked_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('payload', JSONB, nullable=False),
        sa.UniqueConstraint('source', 'source_id'),
    )
    op.create_index('ix_renovation_source_records_building_id', 'renovation_source_records', ['building_id'])
    op.create_table('renovation_history',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('building_id', sa.Integer, sa.ForeignKey('renovation_buildings.id'), nullable=False),
        sa.Column('previous_status', sa.String(20)),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('previous_demolished', sa.Boolean),
        sa.Column('demolished', sa.Boolean, nullable=False),
        sa.Column('source', sa.String(80), nullable=False),
        sa.Column('source_url', sa.Text, nullable=False),
        sa.Column('original_url', sa.Text, nullable=False),
        sa.Column('evidence', sa.Text, nullable=False),
        sa.Column('source_verified_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('detected_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_renovation_history_building_id', 'renovation_history', ['building_id'])
    op.create_table('renovation_sync_state',
        sa.Column('source', sa.String(80), primary_key=True),
        sa.Column('last_attempt_at', sa.DateTime(timezone=True)),
        sa.Column('last_success_at', sa.DateTime(timezone=True)),
        sa.Column('next_attempt_at', sa.DateTime(timezone=True)),
        sa.Column('error', sa.Text),
        sa.Column('imported', sa.Integer, nullable=False, server_default='0'),
        sa.Column('skipped', sa.Integer, nullable=False, server_default='0'),
    )


def downgrade():
    for name in ['renovation_sync_state', 'renovation_history', 'renovation_source_records', 'renovation_buildings']:
        op.drop_table(name)
