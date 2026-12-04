from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map = {str: Text, datetime: DateTime(timezone=True), dict: JSONB}


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'recovering', 'resolved')", name="incidents_status"),
        Index(
            "incidents_one_active_per_failure", "failure_mode_id",
            unique=True, postgresql_where=text("status <> 'resolved'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    failure_mode_id: Mapped[str]
    severity: Mapped[str | None]
    status: Mapped[str]
    opened_at: Mapped[datetime]
    resolved_at: Mapped[datetime | None]
    sla_deadline: Mapped[datetime | None]
    sla_met: Mapped[bool | None]
    recovery_due_at: Mapped[datetime | None]  # when the approved playbook finishes
    snapshot: Mapped[dict]  # the six answers, frozen when the incident opened

    events: Mapped[list["IncidentEvent"]] = relationship(order_by="IncidentEvent.id")
    timers: Mapped[list["EscalationTimer"]] = relationship(order_by="EscalationTimer.level")
    approval: Mapped["Approval | None"] = relationship()


class IncidentEvent(Base):
    """Audit timeline. A database trigger rejects updates and deletes."""

    __tablename__ = "incident_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"), index=True)
    at: Mapped[datetime]
    kind: Mapped[str]  # opened, notified, ...
    message: Mapped[str]


class EscalationTimer(Base):
    __tablename__ = "escalation_timers"

    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"), primary_key=True)
    level: Mapped[int] = mapped_column(primary_key=True)
    due_at: Mapped[datetime]
    fired_at: Mapped[datetime | None]


class Approval(Base):
    """Who was asked to approve the playbook, and who did."""

    __tablename__ = "approvals"

    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"), primary_key=True)
    asked_id: Mapped[str]
    asked_at: Mapped[datetime]
    approved_by: Mapped[str | None]
    approved_at: Mapped[datetime | None]
    reason: Mapped[str | None]


class Decision(Base):
    """One decision proposed by an agent. Its type, policy and approver live in the graph."""

    __tablename__ = "decisions"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="decisions_status"),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="decisions_confidence"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    type_id: Mapped[str]
    agent_id: Mapped[str]
    summary: Mapped[str]
    confidence: Mapped[float]
    evidence: Mapped[list] = mapped_column(JSONB)  # EvidenceType ids the agent attached
    status: Mapped[str]
    proposed_at: Mapped[datetime]
    decided_by: Mapped[str | None]
    decided_at: Mapped[datetime | None]
    reason: Mapped[str | None]


class GraphChange(Base):
    """Who changed accountability, and how. A database trigger rejects updates and deletes."""

    __tablename__ = "graph_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime]
    changed_by: Mapped[str]
    node_id: Mapped[str]
    field: Mapped[str]  # created, edited, or the one link that changed: owner, route, ...
    before: Mapped[list] = mapped_column(JSONB)
    after: Mapped[list] = mapped_column(JSONB)
