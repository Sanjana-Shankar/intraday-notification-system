from __future__ import annotations

from .schemas import Condition, RuleCreate, RuleTemplate, Scope


def list_templates() -> list[RuleTemplate]:
    return [
        RuleTemplate(
            id="queue_sla_dynamic_breached",
            title="Queue SLA breached",
            description="Notify when longest wait is greater than the queue's own SLA target.",
            rule=RuleCreate(
                name="Queue SLA breached",
                event_type="queue_snapshot",
                scope=Scope(queue_ids=["billing"]),
                condition=Condition(field="sla_breached", operator="eq", value=1),
                cooldown_sec=900,
                source="template",
            ),
        ),
        RuleTemplate(
            id="queue_sla_at_risk",
            title="Queue SLA at risk",
            description="Notify when longest wait reaches 80% of the queue SLA target.",
            rule=RuleCreate(
                name="Queue SLA at risk",
                event_type="queue_snapshot",
                scope=Scope(queue_ids=["billing"]),
                condition=Condition(field="sla_at_risk", operator="eq", value=1),
                cooldown_sec=900,
                source="template",
            ),
        ),
        RuleTemplate(
            id="queue_backlog",
            title="Queue backlog",
            description="Notify when tickets waiting exceeds a threshold.",
            rule=RuleCreate(
                name="Queue backlog",
                event_type="queue_snapshot",
                scope=Scope(queue_ids=["billing"]),
                condition=Condition(field="tickets_waiting", operator="gt", value=20),
                cooldown_sec=900,
                source="template",
            ),
        ),
        RuleTemplate(
            id="out_of_adherence",
            title="Out of adherence",
            description="Notify when any agent remains out of adherence for too long.",
            rule=RuleCreate(
                name="Out of adherence",
                event_type="adherence_check",
                scope=Scope(wildcard=True),
                condition=Condition(field="violation_duration_sec", operator="gt", value=600),
                cooldown_sec=900,
                source="template",
            ),
        ),
        RuleTemplate(
            id="team_agents_out_of_adherence",
            title="Team agents out of adherence",
            description="Notify when agents associated with your queue are out of adherence.",
            rule=RuleCreate(
                name="Team agents out of adherence",
                event_type="adherence_check",
                scope=Scope(wildcard=True),
                condition=Condition(field="violation_duration_sec", operator="gte", value=600),
                cooldown_sec=900,
                source="template",
            ),
        ),
        RuleTemplate(
            id="long_call",
            title="Long call",
            description="Notify when an agent has completed a call longer than the threshold.",
            rule=RuleCreate(
                name="Long call",
                event_type="agent_state_change",
                scope=Scope(states=["on_call"], wildcard=True),
                condition=Condition(field="previous_state_duration_sec", operator="gt", value=2700),
                cooldown_sec=900,
                source="template",
            ),
        ),
        RuleTemplate(
            id="urgent_work_not_handled",
            title="Urgent work not handled",
            description="Notify when a queue has urgent work and no available agents.",
            rule=RuleCreate(
                name="Urgent work not handled",
                event_type="queue_snapshot",
                scope=Scope(wildcard=True),
                condition=Condition(field="urgent_not_handled", operator="eq", value=1),
                cooldown_sec=900,
                source="template",
            ),
        ),
    ]
