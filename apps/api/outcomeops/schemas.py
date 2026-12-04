"""What the registry accepts. The YAML import uses the same shapes, plus an id."""
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$", max_length=100)]
EvidenceKind = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^,]+$", max_length=100)]
Minutes = Annotated[int, Field(ge=1, le=100_000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a typo'd field is an error, not silently ignored


class RouteStep(Strict):
    to: str  # a team or a person
    after_min: int = Field(ge=0, le=100_000)


def _in_time_order(steps):
    times = [s.after_min for s in steps]
    if times != sorted(times):
        raise ValueError("each level must come no earlier than the one before")
    return steps


Route = Annotated[list[RouteStep], Field(min_length=1, max_length=10), AfterValidator(_in_time_order)]


class RouteBody(Strict):
    steps: Route


class PlaybookBody(Strict):
    name: Name
    duration_min: Minutes
    approver: str | None = None


class LinkBody(Strict):
    target_id: str


class TeamBody(Strict):
    name: Name
    lead: str | None = None


class PersonBody(Strict):
    name: Name
    title: Name


class DependencyBody(Strict):
    name: Name
    kind: Name | None = None  # API, database, vendor, pipeline...
    team: str | None = None


class OutcomeBody(Strict):
    name: Name
    owner: str | None = None
    criticality: Literal["P1", "P2", "P3", "P4"]
    sla_min: Minutes
    dependencies: list[str] = []


class AgentBody(Strict):
    name: Name
    team: str | None = None


class DecisionTypeBody(Strict):
    name: Name
    value_field: Name | None = None  # what the decision's number means: percent, amount...
    evidence_kinds: list[EvidenceKind] = []
    agents: list[str] = []
    outcomes: list[str] = []


class Cumulative(Strict):
    window_days: int = Field(ge=1, le=3650)
    scope: Literal["subject"] = "subject"
    max_total: float = Field(ge=0, allow_inf_nan=False)


class Rules(Strict):
    max_value: float | None = Field(None, ge=0, allow_inf_nan=False)
    cumulative: Cumulative | None = None
    min_confidence: float | None = Field(None, ge=0, le=1)
    required_evidence: list[EvidenceKind] = []


class ApproverBody(Strict):
    approver: Annotated[str, StringConstraints(pattern=r"^(outcome_owner|team_lead|person:.+)$")] | None = None


class PolicyBody(ApproverBody):
    name: Name
    governs: str
    gated: bool = False
    rules: Rules = Rules()


class FailureModeBody(Strict):
    name: Name
    source: str  # the dependency or agent that fails


class WithId(Strict):
    id: Id


class TeamItem(WithId, TeamBody): ...
class PersonItem(WithId, PersonBody): ...
class DependencyItem(WithId, DependencyBody): ...
class AgentItem(WithId, AgentBody): ...
class DecisionTypeItem(WithId, DecisionTypeBody): ...


class OutcomeItem(WithId, OutcomeBody):
    route: Route | None = None  # fallback for failures without their own route


class PolicyItem(WithId, PolicyBody):
    version: int | None = Field(None, ge=1)


class FailureModeItem(WithId, FailureModeBody):
    route: Route | None = None
    playbook: PlaybookBody | None = None


class OrgFile(Strict):
    """In the order the import applies them."""

    people: list[PersonItem] = []
    teams: list[TeamItem] = []
    dependencies: list[DependencyItem] = []
    outcomes: list[OutcomeItem] = []
    agents: list[AgentItem] = []
    decision_types: list[DecisionTypeItem] = []
    policies: list[PolicyItem] = []
    failure_modes: list[FailureModeItem] = []
