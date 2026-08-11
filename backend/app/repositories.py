from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from .database import row_to_alert, row_to_notification, row_to_rule, row_to_user
from .schemas import RuleCreate, RulePatch


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class UserRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def list(self) -> list[dict[str, Any]]:
        return [row_to_user(row) for row in self.conn.execute("SELECT * FROM users").fetchall()]


class DuplicateRuleError(Exception):
    def __init__(self, existing_rule: dict[str, Any]):
        self.existing_rule = existing_rule
        super().__init__(f"Rule already exists for this role/session: {existing_rule['name']}")


class RuleRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def create(self, payload: RuleCreate) -> dict[str, Any]:
        timestamp = now_iso()
        rule_id = str(uuid.uuid4())
        self._ensure_creator(payload)
        duplicate = self.find_duplicate(payload)
        if duplicate:
            raise DuplicateRuleError(duplicate)
        self.conn.execute(
            """
            INSERT INTO rules (
                id, name, event_type, scope_json, condition_json, cooldown_sec,
                enabled, source, recipient_ids_json, created_by, created_role,
                created_team_queue_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rule_id,
                payload.name,
                payload.event_type,
                payload.scope.model_dump_json(),
                payload.condition.model_dump_json(),
                payload.cooldown_sec,
                1 if payload.enabled else 0,
                payload.source,
                json.dumps(payload.recipient_ids),
                payload.created_by,
                payload.user_context.role if payload.user_context else None,
                payload.user_context.team_queue_id if payload.user_context else None,
                timestamp,
                timestamp,
            ),
        )
        return self.get(rule_id)

    def _ensure_creator(self, payload: RuleCreate) -> None:
        role = payload.user_context.role if payload.user_context else "team_lead"
        name = payload.created_by.replace(":", " ").replace("_", " ").title()
        self.conn.execute(
            "INSERT OR IGNORE INTO users (id, name, role) VALUES (?, ?, ?)",
            (payload.created_by, name, role),
        )

    def find_duplicate(self, payload: RuleCreate) -> dict[str, Any] | None:
        if payload.source != "prompt":
            return None
        candidate_key = self._semantic_key_from_payload(payload)
        for rule in self.list(enabled_only=True):
            if rule.get("source") != "prompt":
                continue
            if self._semantic_key_from_rule(rule) == candidate_key:
                return rule
        return None

    def get(self, rule_id: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
        if not row:
            raise KeyError(rule_id)
        return row_to_rule(row)

    def list(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        query = "SELECT * FROM rules"
        params: tuple[Any, ...] = ()
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY created_at DESC"
        return [row_to_rule(row) for row in self.conn.execute(query, params).fetchall()]

    def patch(self, rule_id: str, payload: RulePatch) -> dict[str, Any]:
        current = self.get(rule_id)
        next_rule = {
            **current,
            **payload.model_dump(exclude_unset=True, exclude_none=True),
            "updated_at": now_iso(),
        }
        self.conn.execute(
            """
            UPDATE rules
            SET name = ?, scope_json = ?, condition_json = ?, cooldown_sec = ?,
                enabled = ?, source = ?, recipient_ids_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                next_rule["name"],
                json.dumps(next_rule["scope"]),
                json.dumps(next_rule["condition"]),
                next_rule["cooldown_sec"],
                1 if next_rule["enabled"] else 0,
                next_rule["source"],
                json.dumps(next_rule["recipient_ids"]),
                next_rule["updated_at"],
                rule_id,
            ),
        )
        return self.get(rule_id)

    def delete(self, rule_id: str) -> None:
        self.conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))

    def _semantic_key_from_payload(self, payload: RuleCreate) -> dict[str, Any]:
        return {
            "session": {
                "created_role": payload.user_context.role if payload.user_context else None,
                "created_team_queue_id": (
                    payload.user_context.team_queue_id if payload.user_context else None
                ),
                "created_by": payload.created_by,
            },
            "event_type": payload.event_type,
            "scope": _normalized_scope(payload.scope.model_dump()),
            "condition": _normalized_condition(payload.condition.model_dump()),
        }

    def _semantic_key_from_rule(self, rule: dict[str, Any]) -> dict[str, Any]:
        return {
            "session": {
                "created_role": rule.get("created_role"),
                "created_team_queue_id": rule.get("created_team_queue_id"),
                "created_by": rule.get("created_by"),
            },
            "event_type": rule["event_type"],
            "scope": _normalized_scope(rule["scope"]),
            "condition": _normalized_condition(rule["condition"]),
        }


def _normalized_scope(scope: dict[str, Any]) -> dict[str, Any]:
    return {
        "queue_ids": sorted(scope.get("queue_ids") or []),
        "agent_ids": sorted(scope.get("agent_ids") or []),
        "states": sorted(scope.get("states") or []),
        "wildcard": bool(scope.get("wildcard")),
    }


def _normalized_condition(condition: dict[str, Any]) -> dict[str, Any]:
    return {
        "field": condition.get("field"),
        "operator": condition.get("operator"),
        "value": float(condition.get("value", 0)),
    }


class AlertRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def latest_for(self, rule_id: str, entity_key: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT * FROM alert_instances
            WHERE rule_id = ? AND entity_key = ?
            ORDER BY started_at DESC
            LIMIT 1
            """,
            (rule_id, entity_key),
        ).fetchone()
        return row_to_alert(row) if row else None

    def create(self, rule_id: str, entity_key: str, event: dict[str, Any]) -> dict[str, Any]:
        alert_id = str(uuid.uuid4())
        timestamp = now_iso()
        self.conn.execute(
            """
            INSERT INTO alert_instances (
                id, rule_id, entity_key, status, started_at, resolved_at,
                cooldown_until, last_notification_at, last_event
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                alert_id,
                rule_id,
                entity_key,
                "alerting",
                timestamp,
                None,
                None,
                timestamp,
                json.dumps(event),
            ),
        )
        return self.get(alert_id)

    def get(self, alert_id: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM alert_instances WHERE id = ?", (alert_id,)).fetchone()
        if not row:
            raise KeyError(alert_id)
        return row_to_alert(row)

    def update_last_event(self, alert_id: str, event: dict[str, Any]) -> None:
        self.conn.execute(
            "UPDATE alert_instances SET last_event = ? WHERE id = ?",
            (json.dumps(event), alert_id),
        )

    def resolve(self, alert_id: str, event: dict[str, Any], cooldown_until: str) -> None:
        self.conn.execute(
            """
            UPDATE alert_instances
            SET status = ?, resolved_at = ?, cooldown_until = ?, last_event = ?
            WHERE id = ?
            """,
            ("cooldown", now_iso(), cooldown_until, json.dumps(event), alert_id),
        )

    def list(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM alert_instances ORDER BY started_at DESC").fetchall()
        return [row_to_alert(row) for row in rows]


class NotificationRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def create(
        self,
        *,
        rule_id: str,
        alert_instance_id: str,
        recipient_id: str,
        title: str,
        message: str,
        channel: str,
        event: dict[str, Any],
    ) -> dict[str, Any]:
        notification_id = str(uuid.uuid4())
        timestamp = now_iso()
        self.conn.execute(
            """
            INSERT INTO notifications (
                id, rule_id, alert_instance_id, recipient_id, title, message,
                channel, event, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                notification_id,
                rule_id,
                alert_instance_id,
                recipient_id,
                title,
                message,
                channel,
                json.dumps(event),
                timestamp,
            ),
        )
        return self.get(notification_id)

    def get(self, notification_id: str) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT * FROM notifications WHERE id = ?", (notification_id,)
        ).fetchone()
        if not row:
            raise KeyError(notification_id)
        return row_to_notification(row)

    def list(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM notifications ORDER BY created_at DESC").fetchall()
        return [row_to_notification(row) for row in rows]


class ProcessedEventRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def seen(self, event_id: str | None) -> bool:
        if not event_id:
            return False
        row = self.conn.execute(
            "SELECT event_id FROM processed_events WHERE event_id = ?", (event_id,)
        ).fetchone()
        return bool(row)

    def mark(self, event_id: str | None) -> None:
        if not event_id:
            return
        self.conn.execute(
            "INSERT OR IGNORE INTO processed_events (event_id, processed_at) VALUES (?, ?)",
            (event_id, now_iso()),
        )
