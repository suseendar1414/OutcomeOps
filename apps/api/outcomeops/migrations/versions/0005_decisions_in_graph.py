"""decisions move to Neo4j; Postgres keeps their append-only log and raw evidence"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"


def upgrade():
    op.drop_table("decisions")
    op.execute("CREATE SEQUENCE decision_numbers")
    op.create_table(
        "decision_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("decision_id", sa.Text, nullable=False, index=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("actor", sa.Text, nullable=False),
        sa.Column("detail", JSONB, nullable=False),
    )
    op.execute("""
        CREATE FUNCTION decision_events_reject_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'decision_events is append-only'; END $$
    """)
    op.execute("""
        CREATE TRIGGER decision_events_append_only
        BEFORE UPDATE OR DELETE OR TRUNCATE ON decision_events
        FOR EACH STATEMENT EXECUTE FUNCTION decision_events_reject_change()
    """)
    op.create_table(
        "evidence_blobs",
        sa.Column("blob_ref", sa.Text, primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
    )


def downgrade():
    raise NotImplementedError("decisions now live in Neo4j")
