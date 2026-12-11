"""What the registry accepts. The YAML import uses the same shapes, plus an id."""
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, JsonValue, StringConstraints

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


class GatedBody(Strict):
    gated: bool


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


class Subject(Strict):
    """What a decision acts on: an account, an employee, an order, a service..."""

    kind: Name
    external_id: Name

    @property
    def id(self):
        return f"{self.kind.lower()}:{self.external_id}"


class Evidence(Strict):
    kind: EvidenceKind
    summary: str | None = Field(None, max_length=2000)
    payload: JsonValue = None  # kept in Postgres: transcripts, large JSON


def _evidence(value):
    return {"kind": value} if isinstance(value, str) else value


class Proposal(Strict):
    decision_type_id: str
    agent_id: str
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    confidence: float = Field(ge=0, le=1)
    outcome_id: str | None = None  # needed only if the decision type affects several
    subject: Subject | None = None
    # Not negative: a "-20" would make room under a cumulative limit.
    value: float | None = Field(None, ge=0, allow_inf_nan=False)
    evidence: list[Annotated[Evidence, BeforeValidator(_evidence)]] = Field([], max_length=50)
    invokes: list[str] = Field([], max_length=50)  # dependencies it will use
    request_id: Name | None = None  # send the same one when retrying, so it counts once
