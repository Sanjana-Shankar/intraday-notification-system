from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .notifications import NotificationRouter
from .repositories import AlertRepository


class AlertManager:
    def __init__(self, alerts: AlertRepository, router: NotificationRouter):
        self.alerts = alerts
        self.router = router

    def transition(
        self,
        rule: dict[str, Any],
        event: dict[str, Any],
        entity_key: str,
        condition_met: bool,
    ) -> dict[str, Any]:
        alert = self.alerts.latest_for(rule["id"], entity_key)
        created_notifications: list[dict[str, Any]] = []
        suppressed = 0
        resolved = 0

        if condition_met:
            if alert and alert["status"] == "alerting":
                self.alerts.update_last_event(alert["id"], event)
                return {"notifications": [], "suppressed": 1, "resolved": 0}

            cooldown_until = _parse_iso(alert.get("cooldown_until")) if alert else None
            if alert and alert["status"] == "cooldown" and cooldown_until and _now() < cooldown_until:
                self.alerts.update_last_event(alert["id"], event)
                return {"notifications": [], "suppressed": 1, "resolved": 0}

            next_alert = self.alerts.create(rule["id"], entity_key, event)
            created_notifications = self.router.route(rule, next_alert, event)
        elif alert and alert["status"] == "alerting":
            cooldown_until = _now() + timedelta(seconds=rule["cooldown_sec"])
            self.alerts.resolve(alert["id"], event, cooldown_until.isoformat())
            resolved = 1

        return {
            "notifications": created_notifications,
            "suppressed": suppressed,
            "resolved": resolved,
        }


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)
