from __future__ import annotations

from fastapi import HTTPException

from .event_source import agent_ids_from_events, queue_ids_from_events
from .queue_utils import canonical_queue_id, canonical_queue_ids
from .schemas import RuleCreate, UserContext

QUEUE_PERMISSION_ERROR = (
    "Do not have permissions or not in the right role only team leads/head of support can support this."
)
TEAM_QUEUE_ERROR = "don't have access to this queue"


def apply_role_permissions(rule: RuleCreate, context: UserContext | None) -> RuleCreate:
    if not context:
        return rule
    available_queue_ids = queue_ids_from_events()
    rule.scope.queue_ids = canonical_queue_ids(rule.scope.queue_ids, available_queue_ids)
    if context.team_queue_id:
        context.team_queue_id = canonical_queue_id(context.team_queue_id, available_queue_ids)

    if context.role == "agent":
        if rule.event_type != "adherence_check":
            raise HTTPException(status_code=403, detail=QUEUE_PERMISSION_ERROR)
        rule.scope.queue_ids = []
        rule.scope.agent_ids = [context.agent_id] if context.agent_id else []
        rule.scope.wildcard = not bool(context.agent_id)
        rule.created_by = "agent"
        rule.recipient_ids = ["agent"]

    elif context.role == "team_lead":
        if not context.team_queue_id:
            raise HTTPException(status_code=403, detail="Team leads must select a queue/team.")
        if rule.event_type == "queue_snapshot":
            requested_queues = set(rule.scope.queue_ids)
            if rule.scope.wildcard or not requested_queues:
                rule.scope.queue_ids = [context.team_queue_id]
                rule.scope.wildcard = False
                requested_queues = {context.team_queue_id}
            if requested_queues - {context.team_queue_id}:
                raise HTTPException(status_code=403, detail=TEAM_QUEUE_ERROR)
            rule.scope.queue_ids = [context.team_queue_id]
            rule.scope.wildcard = False
        elif rule.event_type in {"adherence_check", "agent_state_change"}:
            allowed_agents = set(agent_ids_from_events(context.team_queue_id))
            requested_agents = set(rule.scope.agent_ids)
            if requested_agents - allowed_agents:
                raise HTTPException(status_code=403, detail="don't have access to these agents")
            rule.scope.queue_ids = [context.team_queue_id]
            rule.scope.wildcard = False
        else:
            raise HTTPException(status_code=403, detail="Unsupported team lead rule type.")
        rule.created_by = f"team_lead:{context.team_queue_id}"
        rule.recipient_ids = [f"team_lead:{context.team_queue_id}"]

    elif context.role == "head_of_support":
        if rule.event_type in {"adherence_check", "agent_state_change"}:
            rule.scope.wildcard = not bool(rule.scope.agent_ids or rule.scope.queue_ids)
        rule.created_by = "head_of_support"
        rule.recipient_ids = ["head_of_support"]

    rule.user_context = context
    return rule
