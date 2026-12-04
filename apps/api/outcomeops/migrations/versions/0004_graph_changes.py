"""append-only log of accountability changes"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"


def upgrade():
    op.create_table(
        "graph_changes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changed_by", sa.Text, nullable=False),
        sa.Column("node_id", sa.Text, nullable=False),
        sa.Column("field", sa.Text, nullable=False),
        sa.Column("before", JSONB, nullable=False),
        sa.Column("after", JSONB, nullable=False),
    )
    op.execute("""
        CREATE FUNCTION graph_changes_reject_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'graph_changes is append-only'; END $$
    """)
    op.execute("""
        CREATE TRIGGER graph_changes_append_only
        BEFORE UPDATE OR DELETE OR TRUNCATE ON graph_changes
        FOR EACH STATEMENT EXECUTE FUNCTION graph_changes_reject_change()
    """)


def downgrade():
    op.drop_table("graph_changes")
    op.execute("DROP FUNCTION graph_changes_reject_change")
