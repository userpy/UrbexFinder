"""Keep the Telegram username with bot, website and login profiles."""
from alembic import op
import sqlalchemy as sa

revision = 'web_016'
down_revision = 'web_015'
branch_labels = None
depends_on = None


def upgrade():
    for table in ('users', 'web_users', 'web_telegram_logins'):
        op.add_column(table, sa.Column('username', sa.String(100)))


def downgrade():
    for table in ('web_telegram_logins', 'web_users', 'users'):
        op.drop_column(table, 'username')
