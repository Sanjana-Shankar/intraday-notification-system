from __future__ import annotations

import sqlite3
from typing import Any

from .alerts import AlertManager
from .evaluation import evaluate
from .event_source import all_events
from .notifications import NotificationRouter
from .repositories import AlertRepository, NotificationRepository, ProcessedEventRepository, RuleRepository
from .rule_index import RuleIndex
from .schemas import IntradayEvent


def process_event(conn: sqlite3.Connection, event: dict[str, Any]) -> dict[str, Any]:
    processed_events = ProcessedEventRepository(conn)
    if processed_events.seen(event.get("event_id")):
        return {
            "created_notifications": [],
            "suppressed": 0,
            "resolved": 0,
            "skipped_duplicate": True,
            "matched_rules": 0,
        }

    rules = RuleRepository(conn).list(enabled_only=True)
    rule_index = RuleIndex(rules)
    matches = rule_index.match(event)
    alert_manager = AlertManager(
        AlertRepository(conn),
        NotificationRouter(NotificationRepository(conn)),
    )

    created_notifications: list[dict[str, Any]] = []
    suppressed = 0
    resolved = 0

    for rule in matches:
        condition_met, entity_key = evaluate(rule, event)
        result = alert_manager.transition(rule, event, entity_key, condition_met)
        created_notifications.extend(result["notifications"])
        suppressed += result["suppressed"]
        resolved += result["resolved"]

    processed_events.mark(event.get("event_id"))
    return {
        "created_notifications": created_notifications,
        "suppressed": suppressed,
        "resolved": resolved,
        "skipped_duplicate": False,
        "matched_rules": len(matches),
    }


def backfill_rule_from_jsonl(conn: sqlite3.Connection, rule: dict[str, Any]) -> dict[str, Any]:
    alert_manager = AlertManager(
        AlertRepository(conn),
        NotificationRouter(NotificationRepository(conn)),
    )
    created_notifications: list[dict[str, Any]] = []
    suppressed = 0
    resolved = 0
    matched_events = 0

    for raw_event in all_events():
        event = IntradayEvent(**raw_event).model_dump()
        if event["event_type"] != rule["event_type"]:
            continue
        condition_met, entity_key = evaluate(rule, event)
        if not _rule_scope_matches_entity(rule, event, entity_key):
            continue
        matched_events += 1
        result = alert_manager.transition(rule, event, entity_key, condition_met)
        created_notifications.extend(result["notifications"])
        suppressed += result["suppressed"]
        resolved += result["resolved"]

    return {
        "created_notifications": created_notifications,
        "suppressed": suppressed,
        "resolved": resolved,
        "matched_events": matched_events,
    }


def _rule_scope_matches_entity(rule: dict[str, Any], event: dict[str, Any], entity_key: str) -> bool:
    scope = rule["scope"]
    if scope.get("wildcard"):
        return True
    if event.get("queue_id"):
        return event["queue_id"] in (scope.get("queue_ids") or [])
    if event.get("agent_id"):
        if event["agent_id"] in (scope.get("agent_ids") or []):
            return True
        return bool(set(event.get("queue_ids") or []) & set(scope.get("queue_ids") or []))
    return bool(entity_key)
