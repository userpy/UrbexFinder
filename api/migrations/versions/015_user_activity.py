"""Store user activity from the website and Telegram bot."""
from alembic import op
import sqlalchemy as sa

revision = 'web_015'
down_revision = 'web_014'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'web_user_activity',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('web_users.id', ondelete='SET NULL')),
        sa.Column('telegram_id', sa.BigInteger()),
        sa.Column('nickname', sa.String(100)),
        sa.Column('name', sa.String(100)),
        sa.Column('action', sa.String(200), nullable=False),
        sa.Column('source', sa.String(20), nullable=False),
        sa.Column('result', sa.String(20), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("source IN ('website', 'bot')", name='ck_web_user_activity_source'),
        sa.CheckConstraint("result IN ('completed', 'error')", name='ck_web_user_activity_result'),
    )
    op.create_index('ix_web_user_activity_created_at', 'web_user_activity', ['created_at', 'id'])
    op.create_index('ix_web_user_activity_telegram_id', 'web_user_activity', ['telegram_id'])


def downgrade():
    op.drop_index('ix_web_user_activity_telegram_id', table_name='web_user_activity')
    op.drop_index('ix_web_user_activity_created_at', table_name='web_user_activity')
    op.drop_table('web_user_activity')
