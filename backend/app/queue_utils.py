from __future__ import annotations


def canonical_queue_id(value: str, available_queue_ids: list[str]) -> str:
    normalized = _normalize(value)
    for queue_id in available_queue_ids:
        labels = {
            _normalize(queue_id),
            _normalize(queue_id.replace("_", " ")),
            _normalize(f"{queue_id} queue"),
            _normalize(f"{queue_id.replace('_', ' ')} queue"),
            _normalize(f"{queue_id} team"),
            _normalize(f"{queue_id.replace('_', ' ')} team"),
        }
        if normalized in labels:
            return queue_id
    return value


def canonical_queue_ids(values: list[str], available_queue_ids: list[str]) -> list[str]:
    canonical: list[str] = []
    for value in values:
        queue_id = canonical_queue_id(value, available_queue_ids)
        if queue_id not in canonical:
            canonical.append(queue_id)
    return canonical


def _normalize(value: str) -> str:
    return value.strip().lower().replace("-", " ").replace("_", " ")
