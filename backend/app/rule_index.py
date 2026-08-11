from __future__ import annotations

from collections import defaultdict
from typing import Any


class RuleIndex:
    def __init__(self, rules: list[dict[str, Any]]):
        self.by_event_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.queue_rules: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.agent_rules: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.wildcards: dict[str, list[dict[str, Any]]] = defaultdict(list)

        for rule in rules:
            event_type = rule["event_type"]
            self.by_event_type[event_type].append(rule)
            scope = rule["scope"]

            if scope.get("wildcard"):
                self.wildcards[event_type].append(rule)
                continue

            if event_type == "queue_snapshot":
                for queue_id in scope.get("queue_ids") or []:
                    self.queue_rules[queue_id].append(rule)
            else:
                for agent_id in scope.get("agent_ids") or []:
                    self.agent_rules[agent_id].append(rule)
                for queue_id in scope.get("queue_ids") or []:
                    self.queue_rules[queue_id].append(rule)

    def match(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        event_type = event["event_type"]
        matched: dict[str, dict[str, Any]] = {
            rule["id"]: rule for rule in self.wildcards.get(event_type, [])
        }

        queue_id = event.get("queue_id")
        if queue_id:
            matched.update({rule["id"]: rule for rule in self.queue_rules.get(queue_id, [])})

        for queue in event.get("queue_ids") or []:
            matched.update({rule["id"]: rule for rule in self.queue_rules.get(queue, [])})

        agent_id = event.get("agent_id")
        if agent_id:
            matched.update({rule["id"]: rule for rule in self.agent_rules.get(agent_id, [])})

        return list(matched.values())
