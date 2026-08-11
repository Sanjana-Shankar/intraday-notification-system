from __future__ import annotations

from datetime import datetime
from typing import Any


def evaluate(rule: dict[str, Any], event: dict[str, Any]) -> tuple[bool, str]:
    event_type = rule["event_type"]
    if event_type == "queue_snapshot":
        return evaluate_queue_rule(rule, event)
    if event_type == "adherence_check":
        return evaluate_adherence_rule(rule, event)
    if event_type == "agent_state_change":
        return evaluate_state_rule(rule, event)
    return False, entity_key(event)


def evaluate_queue_rule(rule: dict[str, Any], event: dict[str, Any]) -> tuple[bool, str]:
    condition = rule["condition"]
    actual = queue_metric_value(condition["field"], event)
    return compare(actual, condition["operator"], float(condition["value"])), entity_key(event)


def queue_metric_value(field: str, event: dict[str, Any]) -> float:
    if field == "sla_breached":
        return 1.0 if _sla_breached(event) else 0.0
    if field == "sla_at_risk":
        return 1.0 if _sla_at_risk(event) else 0.0
    if field == "urgent_not_handled":
        return 1.0 if _urgent_not_handled(event) else 0.0
    return float(event.get(field) or 0)


def evaluate_adherence_rule(rule: dict[str, Any], event: dict[str, Any]) -> tuple[bool, str]:
    condition = rule["condition"]
    if condition["field"] != "violation_duration_sec":
        return False, entity_key(event)
    if not event.get("in_violation"):
        return False, entity_key(event)
    duration = _violation_duration_sec(event)
    event["violation_duration_sec"] = duration
    return compare(duration, condition["operator"], float(condition["value"])), entity_key(event)


def evaluate_state_rule(rule: dict[str, Any], event: dict[str, Any]) -> tuple[bool, str]:
    scope_states = rule["scope"].get("states") or []
    if scope_states and event.get("previous_state") not in scope_states:
        return False, entity_key(event)

    condition = rule["condition"]
    actual = float(event.get(condition["field"]) or 0)
    return compare(actual, condition["operator"], float(condition["value"])), entity_key(event)


def entity_key(event: dict[str, Any]) -> str:
    if event.get("queue_id"):
        return f"queue:{event['queue_id']}"
    if event.get("agent_id"):
        return f"agent:{event['agent_id']}"
    return f"event:{event.get('event_type', 'unknown')}"


def _violation_duration_sec(event: dict[str, Any]) -> float:
    started_at = event.get("violation_started_at")
    occurred_at = event.get("occurred_at")
    if not started_at or not occurred_at:
        return 0
    try:
        start = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        end = datetime.fromisoformat(occurred_at.replace("Z", "+00:00"))
    except ValueError:
        return 0
    return max(0, (end - start).total_seconds())


def compare(actual: float, operator: str, threshold: float) -> bool:
    if operator == "gt":
        return actual > threshold
    if operator == "gte":
        return actual >= threshold
    if operator == "lt":
        return actual < threshold
    if operator == "lte":
        return actual <= threshold
    if operator == "eq":
        return actual == threshold
    raise ValueError(f"Unsupported operator: {operator}")


def _sla_breached(event: dict[str, Any]) -> bool:
    sla_target = event.get("sla_target_sec")
    if sla_target is None:
        return False
    return float(event.get("longest_wait_sec") or 0) > float(sla_target)


def _sla_at_risk(event: dict[str, Any]) -> bool:
    sla_target = event.get("sla_target_sec")
    if sla_target is None:
        return False
    longest_wait = float(event.get("longest_wait_sec") or 0)
    target = float(sla_target)
    return longest_wait >= target * 0.8 and longest_wait <= target


def _urgent_not_handled(event: dict[str, Any]) -> bool:
    tickets_waiting = int(event.get("tickets_waiting") or 0)
    agents_available = int(event.get("agents_available") or 0)
    sla_target = event.get("sla_target_sec")
    longest_wait = float(event.get("longest_wait_sec") or 0)
    sla_pressure = sla_target is not None and longest_wait >= float(sla_target) * 0.8
    return tickets_waiting > 0 and agents_available == 0 and sla_pressure
