"""incidents and their append-only timeline"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None


def upgrade():
    op.create_table(
        "incidents",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("failure_mode_id", sa.Text, nullable=False),
        sa.Column("severity", sa.Text),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("sla_deadline", sa.DateTime(timezone=True)),
        sa.Column("sla_met", sa.Boolean),
        sa.Column("snapshot", JSONB, nullable=False),
        sa.CheckConstraint("status IN ('open', 'recovering', 'resolved')", name="incidents_status"),
    )
    op.create_index(
        "incidents_one_active_per_failure", "incidents", ["failure_mode_id"],
        unique=True, postgresql_where=sa.text("status <> 'resolved'"),
    )
    op.create_table(
        "incident_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("incident_id", sa.Integer, sa.ForeignKey("incidents.id"), nullable=False, index=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("message", sa.Text, nullable=False),
    )
    op.execute("""
        CREATE FUNCTION incident_events_reject_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'incident_events is append-only'; END $$
    """)
    op.execute("""
        CREATE TRIGGER incident_events_append_only
        BEFORE UPDATE OR DELETE OR TRUNCATE ON incident_events
        FOR EACH STATEMENT EXECUTE FUNCTION incident_events_reject_change()
    """)


def downgrade():
    op.drop_table("incident_events")
    op.execute("DROP FUNCTION incident_events_reject_change")
    op.drop_table("incidents")
