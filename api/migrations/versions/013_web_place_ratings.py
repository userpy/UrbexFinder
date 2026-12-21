"""Allow website accounts to rate places in the shared rating table."""
from alembic import op

revision = 'web_013'
down_revision = '20261116_0010'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE place_ratings ALTER COLUMN user_id DROP NOT NULL')
    op.execute('ALTER TABLE place_ratings ADD COLUMN web_user_id integer REFERENCES web_users(id) ON DELETE CASCADE')
    op.execute('ALTER TABLE place_ratings ADD CONSTRAINT uq_place_ratings_place_web_user UNIQUE (place_id, web_user_id)')
    op.execute('ALTER TABLE place_ratings ADD CONSTRAINT ck_place_ratings_author CHECK ((user_id IS NULL) <> (web_user_id IS NULL))')


def downgrade():
    op.execute('DELETE FROM place_ratings WHERE web_user_id IS NOT NULL')
    op.execute('ALTER TABLE place_ratings DROP CONSTRAINT ck_place_ratings_author')
    op.execute('ALTER TABLE place_ratings DROP COLUMN web_user_id')
    op.execute('ALTER TABLE place_ratings ALTER COLUMN user_id SET NOT NULL')
