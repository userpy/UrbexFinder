"""Allow website accounts to share nonexistent-place reports with the bot."""
from alembic import op

revision = 'web_014'
down_revision = 'web_013'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE place_nonexistent_reports ALTER COLUMN user_id DROP NOT NULL')
    op.execute('ALTER TABLE place_nonexistent_reports ADD COLUMN web_user_id integer REFERENCES web_users(id) ON DELETE CASCADE')
    op.execute('ALTER TABLE place_nonexistent_reports ADD CONSTRAINT uq_place_nonexistent_reports_place_web_user UNIQUE (place_id, web_user_id)')
    op.execute('ALTER TABLE place_nonexistent_reports ADD CONSTRAINT ck_place_nonexistent_reports_author CHECK ((user_id IS NULL) <> (web_user_id IS NULL))')


def downgrade():
    op.execute('''UPDATE places p SET nonexistent_reports_count=greatest(0, p.nonexistent_reports_count-r.count)
                  FROM (SELECT place_id, count(*) AS count FROM place_nonexistent_reports
                        WHERE web_user_id IS NOT NULL GROUP BY place_id) r WHERE p.id=r.place_id''')
    op.execute('DELETE FROM place_nonexistent_reports WHERE web_user_id IS NOT NULL')
    op.execute('ALTER TABLE place_nonexistent_reports DROP CONSTRAINT ck_place_nonexistent_reports_author')
    op.execute('ALTER TABLE place_nonexistent_reports DROP COLUMN web_user_id')
    op.execute('ALTER TABLE place_nonexistent_reports ALTER COLUMN user_id SET NOT NULL')
