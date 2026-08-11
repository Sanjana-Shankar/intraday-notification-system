from __future__ import annotations

import json
from pathlib import Path
from typing import Any

EVENTS_PATH = Path(__file__).resolve().parents[2] / "events.jsonl"


def read_events() -> list[dict[str, Any]]:
    if not EVENTS_PATH.exists():
        return []

    events: list[dict[str, Any]] = []
    with EVENTS_PATH.open("r", encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue
            events.append(json.loads(line))
    return events


def normalize_event(event: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(event)
    normalized["event_type"] = normalized.pop("event_type", normalized.pop("type", None))
    normalized["occurred_at"] = normalized.pop("occurred_at", normalized.pop("ts", None))
    if normalized.get("queue_ids") is None:
        normalized["queue_ids"] = []
    if normalized["event_type"] == "queue_snapshot":
        for field in (
            "tickets_waiting",
            "longest_wait_sec",
            "agents_available",
            "agents_on_call",
            "volume_last_15m",
            "volume_forecast_next_15m",
        ):
            if normalized.get(field) is None:
                normalized[field] = 0
    return normalized


def queue_ids_from_events() -> list[str]:
    queue_ids: set[str] = set()
    for event in read_events():
        if event.get("queue_id"):
            queue_ids.add(str(event["queue_id"]))
        for queue_id in event.get("queue_ids") or []:
            queue_ids.add(str(queue_id))
    return sorted(queue_ids)


def agent_ids_from_events(queue_id: str | None = None) -> list[str]:
    agent_ids: set[str] = set()
    for event in read_events():
        if not event.get("agent_id"):
            continue
        event_queue_ids = event.get("queue_ids") or []
        if queue_id is None or queue_id in event_queue_ids:
            agent_ids.add(str(event["agent_id"]))
    return sorted(agent_ids)


def agent_summaries() -> list[dict[str, Any]]:
    summaries: dict[str, dict[str, Any]] = {}
    for raw_event in read_events():
        event = normalize_event(raw_event)
        agent_id = event.get("agent_id")
        if not agent_id:
            continue
        summary = summaries.setdefault(
            agent_id,
            {
                "agent_id": agent_id,
                "queue_ids": set(),
                "event_count": 0,
                "adherence_event_count": 0,
                "state_change_count": 0,
                "last_seen_at": event.get("occurred_at"),
            },
        )
        summary["event_count"] += 1
        summary["queue_ids"].update(event.get("queue_ids") or [])
        summary["last_seen_at"] = _latest(summary["last_seen_at"], event.get("occurred_at"))
        if event.get("event_type") == "adherence_check":
            summary["adherence_event_count"] += 1
        elif event.get("event_type") == "agent_state_change":
            summary["state_change_count"] += 1

    return [
        {**summary, "queue_ids": sorted(summary["queue_ids"])}
        for summary in sorted(summaries.values(), key=lambda item: item["agent_id"])
    ]


def queue_summaries() -> list[dict[str, Any]]:
    summaries: dict[str, dict[str, Any]] = {}

    for raw_event in read_events():
        event = normalize_event(raw_event)
        event_type = event.get("event_type")
        queue_ids = _event_queue_ids(event)

        for queue_id in queue_ids:
            summary = summaries.setdefault(
                queue_id,
                {
                    "queue_id": queue_id,
                    "event_count": 0,
                    "queue_snapshot_count": 0,
                    "agent_event_count": 0,
                    "max_tickets_waiting": 0,
                    "max_longest_wait_sec": 0,
                    "latest_snapshot": None,
                    "first_seen_at": event.get("occurred_at"),
                    "last_seen_at": event.get("occurred_at"),
                },
            )
            summary["event_count"] += 1
            summary["first_seen_at"] = _earliest(summary["first_seen_at"], event.get("occurred_at"))
            summary["last_seen_at"] = _latest(summary["last_seen_at"], event.get("occurred_at"))

            if event_type == "queue_snapshot":
                summary["queue_snapshot_count"] += 1
                latest_snapshot = summary["latest_snapshot"]
                if not latest_snapshot or _latest(
                    latest_snapshot.get("occurred_at"),
                    event.get("occurred_at"),
                ) == event.get("occurred_at"):
                    summary["latest_snapshot"] = event
                summary["max_tickets_waiting"] = max(
                    summary["max_tickets_waiting"],
                    int(event.get("tickets_waiting") or 0),
                )
                summary["max_longest_wait_sec"] = max(
                    summary["max_longest_wait_sec"],
                    int(event.get("longest_wait_sec") or 0),
                )
            elif event_type in {"agent_state_change", "adherence_check"}:
                summary["agent_event_count"] += 1

    return sorted(summaries.values(), key=lambda item: item["queue_id"])


def queue_snapshot_events() -> list[dict[str, Any]]:
    events = [
        normalize_event(event)
        for event in read_events()
        if event.get("type") == "queue_snapshot" or event.get("event_type") == "queue_snapshot"
    ]
    return sorted(events, key=lambda event: event.get("occurred_at") or "")


def all_events() -> list[dict[str, Any]]:
    return sorted(
        [normalize_event(event) for event in read_events()],
        key=lambda event: event.get("occurred_at") or "",
    )


def _event_queue_ids(event: dict[str, Any]) -> list[str]:
    if event.get("queue_id"):
        return [str(event["queue_id"])]
    return [str(queue_id) for queue_id in event.get("queue_ids") or []]


def _earliest(current: str | None, candidate: str | None) -> str | None:
    if not current:
        return candidate
    if not candidate:
        return current
    return min(current, candidate)


def _latest(current: str | None, candidate: str | None) -> str | None:
    if not current:
        return candidate
    if not candidate:
        return current
    return max(current, candidate)
