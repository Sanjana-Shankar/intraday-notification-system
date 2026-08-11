from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

EventType = Literal["queue_snapshot", "adherence_check", "agent_state_change"]
Operator = Literal["gt", "gte", "lt", "lte", "eq"]
RuleStatus = Literal["alerting", "cooldown", "resolved"]
RuleSource = Literal["prompt", "template", "structured"]

QueueMetric = Literal[
    "tickets_waiting",
    "longest_wait_sec",
    "sla_breached",
    "sla_at_risk",
    "urgent_not_handled",
    "agents_available",
    "agents_on_call",
    "volume_last_15m",
    "volume_forecast_next_15m",
]

AdherenceMetric = Literal["violation_duration_sec"]
StateMetric = Literal["previous_state_duration_sec"]
RuleMetric = QueueMetric | AdherenceMetric | StateMetric


class User(BaseModel):
    id: str
    name: str
    role: Literal["agent", "team_lead", "head_of_support"]
    team_queue_id: str | None = None


class UserContext(BaseModel):
    role: Literal["agent", "team_lead", "head_of_support"]
    team_queue_id: str | None = None
    agent_id: str | None = None


class Scope(BaseModel):
    queue_ids: list[str] = Field(default_factory=list)
    agent_ids: list[str] = Field(default_factory=list)
    states: list[str] = Field(default_factory=list)
    wildcard: bool = False


class Condition(BaseModel):
    field: RuleMetric
    operator: Operator
    value: float


class RuleBase(BaseModel):
    name: str
    event_type: EventType
    scope: Scope = Field(default_factory=Scope)
    condition: Condition
    cooldown_sec: int = Field(default=900, ge=0, le=86_400)
    recipient_ids: list[str] = Field(default_factory=lambda: ["me"])
    enabled: bool = True
    source: RuleSource = "structured"


class RuleCreate(RuleBase):
    created_by: str = "me"
    user_context: UserContext | None = None


class RulePatch(BaseModel):
    name: str | None = None
    scope: Scope | None = None
    condition: Condition | None = None
    cooldown_sec: int | None = Field(default=None, ge=0, le=86_400)
    recipient_ids: list[str] | None = None
    enabled: bool | None = None


class Rule(RuleBase):
    id: str
    created_by: str
    created_role: str | None = None
    created_team_queue_id: str | None = None
    created_at: str
    updated_at: str


class InterpretRuleRequest(BaseModel):
    prompt: str = Field(..., min_length=5)
    provider: Literal["gemini", "deterministic"] = "gemini"
    user_context: UserContext | None = None


class InterpretRuleResponse(BaseModel):
    interpreted_rule: RuleCreate
    provider: str
    used_llm: bool
    notes: str


class CreateRuleFromPromptRequest(BaseModel):
    prompt: str = Field(..., min_length=5)
    cooldown_sec: int = Field(default=900, ge=0, le=86_400)
    recipient_ids: list[str] = Field(default_factory=lambda: ["me"])
    created_by: str = "me"
    provider: Literal["gemini", "deterministic"] = "gemini"
    user_context: UserContext | None = None


class IntradayEvent(BaseModel):
    event_id: str | None = None
    event_type: EventType
    occurred_at: str | None = None
    queue_id: str | None = None
    queue_ids: list[str] = Field(default_factory=list)
    agent_id: str | None = None
    tickets_waiting: int = 0
    longest_wait_sec: int = 0
    sla_target_sec: int | None = None
    agents_available: int = 0
    agents_on_call: int = 0
    volume_last_15m: int = 0
    volume_forecast_next_15m: int = 0
    scheduled_state: str | None = None
    actual_state: str | None = None
    in_violation: bool | None = None
    violation_started_at: str | None = None
    previous_state: str | None = None
    previous_state_duration_sec: int | None = None
    new_state: str | None = None

    class Config:
        extra = "allow"


class QueueSummary(BaseModel):
    queue_id: str
    event_count: int
    queue_snapshot_count: int
    agent_event_count: int
    max_tickets_waiting: int
    max_longest_wait_sec: int
    latest_snapshot: dict[str, Any] | None
    first_seen_at: str | None
    last_seen_at: str | None


class AgentSummary(BaseModel):
    agent_id: str
    queue_ids: list[str]
    event_count: int
    adherence_event_count: int
    state_change_count: int
    last_seen_at: str | None


class AlertInstance(BaseModel):
    id: str
    rule_id: str
    entity_key: str
    status: RuleStatus
    started_at: str
    resolved_at: str | None = None
    cooldown_until: str | None = None
    last_notification_at: str | None = None
    last_event: dict[str, Any]


class Notification(BaseModel):
    id: str
    rule_id: str
    alert_instance_id: str
    recipient_id: str
    title: str
    message: str
    channel: Literal["console", "api"] = "console"
    created_at: str
    event: dict[str, Any]


class EventIngestResponse(BaseModel):
    created_notifications: list[Notification]
    suppressed: int
    resolved: int
    skipped_duplicate: bool = False
    matched_rules: int = 0


class DemoRunResponse(BaseModel):
    processed_events: list[IntradayEvent]
    notifications: list[Notification]
    alerts: list[AlertInstance]
    skipped_duplicates: int


class RuleTemplate(BaseModel):
    id: str
    title: str
    description: str
    rule: RuleCreate
