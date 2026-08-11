from __future__ import annotations

from typing import Any

from .repositories import NotificationRepository


class NotificationRouter:
    def __init__(self, repository: NotificationRepository):
        self.repository = repository

    def route(self, rule: dict[str, Any], alert: dict[str, Any], event: dict[str, Any]) -> list[dict[str, Any]]:
        title = _title(rule, event)
        message = _message(rule, event)
        notifications = []
        for recipient_id in rule["recipient_ids"]:
            notification = self.repository.create(
                rule_id=rule["id"],
                alert_instance_id=alert["id"],
                recipient_id=recipient_id,
                title=title,
                message=message,
                channel="console",
                event=event,
            )
            print(f"[notification:{recipient_id}] {title} - {message}")
            notifications.append(notification)
        return notifications


def _title(rule: dict[str, Any], event: dict[str, Any]) -> str:
    if event["event_type"] == "queue_snapshot":
        if rule.get("created_role") == "head_of_support":
            return f"{str(event.get('queue_id', 'Queue')).title()} queue summary"
        return f"{str(event.get('queue_id', 'Queue')).title()} queue alert"
    if event["event_type"] == "adherence_check":
        return f"{event.get('agent_id', 'Agent')} adherence alert"
    return f"{event.get('agent_id', 'Agent')} state alert"


def _message(rule: dict[str, Any], event: dict[str, Any]) -> str:
    if rule.get("created_role") == "head_of_support" and event["event_type"] == "queue_snapshot":
        return _head_of_support_message(rule, event)

    condition = rule["condition"]
    field = condition["field"]
    value = event.get(field)
    if field == "sla_breached":
        value = _sla_description(event)
    elif field == "sla_at_risk":
        value = _sla_description(event)
    elif field == "urgent_not_handled":
        value = _urgent_work_description(event)
    if field == "violation_duration_sec":
        value = f"{int(float(value or 0) // 60)}m {int(float(value or 0) % 60)}s"
    return f"{rule['name']}: {field} is {value}; rule is {field} {condition['operator']} {condition['value']:g}."


def _head_of_support_message(rule: dict[str, Any], event: dict[str, Any]) -> str:
    queue = str(event.get("queue_id", "queue")).title()
    waiting = int(event.get("tickets_waiting") or 0)
    longest_wait = int(event.get("longest_wait_sec") or 0)
    sla = event.get("sla_target_sec")
    urgent = waiting >= 20 or (isinstance(sla, int) and longest_wait > sla)

    if urgent:
        return (
            f"Urgent {queue} situation: {waiting} tickets waiting, "
            f"longest wait is {longest_wait // 60}m {longest_wait % 60}s, "
            f"SLA target is {sla or 'n/a'}s. Triggered rule: "
            f"{rule['condition']['field']} {rule['condition']['operator']} {rule['condition']['value']:g}."
        )

    return (
        f"Summary: {queue} has {waiting} tickets waiting; "
        f"longest wait is {longest_wait // 60}m {longest_wait % 60}s."
    )


def _sla_description(event: dict[str, Any]) -> str:
    longest_wait = int(event.get("longest_wait_sec") or 0)
    sla = event.get("sla_target_sec")
    return f"longest wait {longest_wait}s vs SLA {sla or 'n/a'}s"


def _urgent_work_description(event: dict[str, Any]) -> str:
    waiting = int(event.get("tickets_waiting") or 0)
    available = int(event.get("agents_available") or 0)
    longest_wait = int(event.get("longest_wait_sec") or 0)
    sla = event.get("sla_target_sec")
    return f"{waiting} waiting, {available} available, longest wait {longest_wait}s vs SLA {sla or 'n/a'}s"
