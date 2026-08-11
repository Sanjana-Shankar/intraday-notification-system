from __future__ import annotations

import json
import os
import re
from pathlib import Path

from fastapi import HTTPException
from dotenv import load_dotenv
from pydantic import ValidationError

from .queue_utils import canonical_queue_ids
from .schemas import Condition, InterpretRuleResponse, RuleCreate, Scope, UserContext

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

try:
    from google import genai
    from google.genai import types
except ImportError:  # pragma: no cover - optional dependency path
    genai = None
    types = None


RULE_INTERPRETATION_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "event_type": {
            "type": "string",
            "enum": ["queue_snapshot", "adherence_check", "agent_state_change"],
        },
        "scope": {
            "type": "object",
            "properties": {
                "queue_ids": {"type": "array", "items": {"type": "string"}},
                "agent_ids": {"type": "array", "items": {"type": "string"}},
                "states": {"type": "array", "items": {"type": "string"}},
                "wildcard": {"type": "boolean"},
            },
            "required": ["queue_ids", "agent_ids", "states", "wildcard"],
        },
        "condition": {
            "type": "object",
            "properties": {
                "field": {"type": "string"},
                "operator": {"type": "string", "enum": ["gt", "gte", "lt", "lte", "eq"]},
                "value": {"type": "number"},
            },
            "required": ["field", "operator", "value"],
        },
        "cooldown_sec": {"type": "integer"},
        "recipient_ids": {"type": "array", "items": {"type": "string"}},
        "enabled": {"type": "boolean"},
        "created_by": {"type": "string"},
    },
    "required": [
        "name",
        "event_type",
        "scope",
        "condition",
        "cooldown_sec",
        "recipient_ids",
        "enabled",
        "created_by",
    ],
}


QUEUE_METRICS = {
    "tickets_waiting",
    "longest_wait_sec",
    "sla_breached",
    "sla_at_risk",
    "urgent_not_handled",
    "agents_available",
    "agents_on_call",
    "volume_last_15m",
    "volume_forecast_next_15m",
}


def interpret_rule_prompt(
    prompt: str,
    available_queue_ids: list[str],
    provider: str = "gemini",
    user_context: UserContext | None = None,
) -> InterpretRuleResponse:
    if provider == "gemini" and os.getenv("GEMINI_API_KEY") and genai and types:
        try:
            rule = _interpret_with_gemini(prompt, available_queue_ids, user_context)
            rule.source = "prompt"
            return InterpretRuleResponse(
                interpreted_rule=rule,
                provider="gemini",
                used_llm=True,
                notes="Interpreted with Gemini structured output. Confirm before saving.",
            )
        except Exception as exc:
            fallback = _interpret_deterministically(prompt, available_queue_ids, user_context)
            fallback.source = "prompt"
            return InterpretRuleResponse(
                interpreted_rule=fallback,
                provider="deterministic_fallback",
                used_llm=False,
                notes=f"Gemini interpretation failed, so deterministic parsing was used: {exc}",
            )

    rule = _interpret_deterministically(prompt, available_queue_ids, user_context)
    rule.source = "prompt"
    return InterpretRuleResponse(
        interpreted_rule=rule,
        provider="deterministic",
        used_llm=False,
        notes="Set GEMINI_API_KEY to enable LLM-backed interpretation.",
    )


def _interpret_with_gemini(
    prompt: str,
    available_queue_ids: list[str],
    user_context: UserContext | None,
) -> RuleCreate:
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    model = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
    system_prompt = (
        "Convert an operations notification request into exactly one structured rule. "
        "Available queues are: "
        f"{', '.join(available_queue_ids)}. "
        "For scope.queue_ids, return only exact queue ids from that list. "
        "For example use 'billing', not 'billing queue'. "
        "Supported queue metrics: tickets_waiting, longest_wait_sec, agents_available, "
        "agents_on_call, volume_last_15m, volume_forecast_next_15m, "
        "sla_breached, sla_at_risk, urgent_not_handled. For SLA breach prompts, use field sla_breached, "
        "operator eq, value 1. For SLA at-risk prompts, use field sla_at_risk, operator eq, value 1. "
        "For prompts about team leads not handling urgent work, urgent tasks not being handled, "
        "or urgent queue work not being taken care of, use queue_snapshot with field urgent_not_handled, "
        "operator eq, value 1. "
        "For adherence, use event_type adherence_check and condition field violation_duration_sec. "
        "For long calls, use event_type agent_state_change, scope.states ['on_call'], "
        "and condition field previous_state_duration_sec. "
        "Head of support can ask about all queues, team leads, and agents. Team leads can ask about "
        "their selected queue and agents associated with that queue. Agents can ask only about themselves. "
        "For phrases like 'me', 'I', or 'my agents', use wildcard true unless the user names "
        "an explicit dataset agent id such as a_19. Do not use agent id 'me'. "
        "Use recipient_ids ['me'], created_by 'me', enabled true unless the user says otherwise. "
        "If no cooldown is specified, use 900 seconds."
    )
    response = client.models.generate_content(
        model=model,
        contents=f"{system_prompt}\n\nUser context: {user_context.model_dump() if user_context else {}}\nUser request: {prompt}",
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=RULE_INTERPRETATION_SCHEMA,
        ),
    )
    payload = json.loads(response.text or "{}")
    return _validate_interpreted_rule(payload, available_queue_ids)


def _interpret_deterministically(
    prompt: str,
    available_queue_ids: list[str],
    user_context: UserContext | None = None,
) -> RuleCreate:
    normalized = prompt.strip().lower()
    queue_id = _find_queue_id(normalized, available_queue_ids)

    if re.search(r"urgent|important|priority|not taking care|not handling|not handled", normalized):
        scoped_queue = queue_id
        if not scoped_queue and user_context and user_context.role == "team_lead":
            scoped_queue = user_context.team_queue_id
        return RuleCreate(
            name=f"{(scoped_queue or 'All queues').title()} urgent work not handled",
            event_type="queue_snapshot",
            scope=Scope(queue_ids=[scoped_queue] if scoped_queue else [], wildcard=not bool(scoped_queue)),
            condition=Condition(field="urgent_not_handled", operator="eq", value=1),
            cooldown_sec=900,
        )

    if "adherence" in normalized:
        threshold = _duration_or_number(normalized, default=600)
        return RuleCreate(
            name="Out of adherence",
            event_type="adherence_check",
            scope=Scope(wildcard=True),
            condition=Condition(field="violation_duration_sec", operator="gte", value=threshold),
            cooldown_sec=900,
        )

    if "call" in normalized:
        threshold = _duration_or_number(normalized, default=2700)
        return RuleCreate(
            name="Long call",
            event_type="agent_state_change",
            scope=Scope(
                queue_ids=[user_context.team_queue_id] if user_context and user_context.role == "team_lead" and user_context.team_queue_id else [],
                states=["on_call"],
                wildcard=not (user_context and user_context.role == "team_lead" and user_context.team_queue_id),
            ),
            condition=Condition(field="previous_state_duration_sec", operator="gt", value=threshold),
            cooldown_sec=900,
        )

    if queue_id and ("sla" in normalized or "service level" in normalized):
        if re.search(r"risk|near|nears|approach|approaching|close", normalized):
            return RuleCreate(
                name=f"{queue_id.title()} SLA at risk",
                event_type="queue_snapshot",
                scope=Scope(queue_ids=[queue_id]),
                condition=Condition(field="sla_at_risk", operator="eq", value=1),
                cooldown_sec=900,
            )
        return RuleCreate(
            name=f"{queue_id.title()} SLA breached",
            event_type="queue_snapshot",
            scope=Scope(queue_ids=[queue_id]),
            condition=Condition(field="sla_breached", operator="eq", value=1),
            cooldown_sec=900,
        )

    metric = _find_queue_metric(normalized)
    operator = _find_operator(normalized)
    threshold = _duration_or_number(normalized, default=None)

    if not queue_id or not metric or not operator or threshold is None:
        raise HTTPException(
            status_code=422,
            detail=(
                "Could not interpret this rule. Try a queue rule like "
                "'Tell me when tier_2 has more than 7 tickets waiting', "
                "or set GEMINI_API_KEY for broader language support."
            ),
        )

    return RuleCreate(
        name=f"{queue_id.title()} {metric.replace('_', ' ')}",
        event_type="queue_snapshot",
        scope=Scope(queue_ids=[queue_id]),
        condition=Condition(field=metric, operator=operator, value=threshold),
        cooldown_sec=900,
    )


def _validate_interpreted_rule(payload: dict, available_queue_ids: list[str]) -> RuleCreate:
    try:
        rule = RuleCreate.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=f"LLM returned an invalid rule: {exc}") from exc

    if rule.event_type == "queue_snapshot":
        rule.scope.queue_ids = canonical_queue_ids(rule.scope.queue_ids, available_queue_ids)
        unknown = set(rule.scope.queue_ids) - set(available_queue_ids)
        if unknown and not rule.scope.wildcard:
            raise HTTPException(status_code=422, detail=f"Unknown queue ids: {sorted(unknown)}")
        if rule.condition.field not in QUEUE_METRICS:
            raise HTTPException(status_code=422, detail="Queue rules must use a queue metric.")
    elif any(agent_id in {"me", "myself", "self"} for agent_id in rule.scope.agent_ids):
        rule.scope.agent_ids = []
        rule.scope.wildcard = True

    return rule


def _find_queue_id(prompt: str, available_queue_ids: list[str]) -> str | None:
    for queue_id in sorted(available_queue_ids, key=len, reverse=True):
        labels = {queue_id.lower(), queue_id.lower().replace("_", " ")}
        if any(re.search(rf"\b{re.escape(label)}\b", prompt) for label in labels):
            return queue_id
    return None


def _find_queue_metric(prompt: str) -> str | None:
    patterns = [
        (r"tickets?\s+(?:waiting|queued)|waiting\s+tickets?", "tickets_waiting"),
        (r"sla.*risk|risk.*sla|near.*sla|approach.*sla|close.*sla", "sla_at_risk"),
        (r"sla|service\s+level", "sla_breached"),
        (r"longest\s+wait|wait\s+time|sla", "longest_wait_sec"),
        (r"agents?\s+available", "agents_available"),
        (r"agents?\s+on\s+call", "agents_on_call"),
        (r"last\s+15", "volume_last_15m"),
        (r"forecast", "volume_forecast_next_15m"),
    ]
    return next((value for pattern, value in patterns if re.search(pattern, prompt)), None)


def _find_operator(prompt: str) -> str | None:
    patterns = [
        (r"at least|greater than or equal", "gte"),
        (r"more than|greater than|above|over|exceeds?", "gt"),
        (r"at most|less than or equal", "lte"),
        (r"less than|below|under", "lt"),
        (r"equal to|equals|is exactly", "eq"),
    ]
    return next((value for pattern, value in patterns if re.search(pattern, prompt)), None)


def _duration_or_number(prompt: str, default: int | None) -> float | None:
    duration = re.search(r"\b(\d+(?:\.\d+)?)\s*(minutes?|mins?|m)\b", prompt)
    if duration:
        return float(duration.group(1)) * 60
    seconds = re.search(r"\b(\d+(?:\.\d+)?)\s*(seconds?|secs?|s)\b", prompt)
    if seconds:
        return float(seconds.group(1))
    number = re.search(r"\b(\d+(?:\.\d+)?)\b", prompt)
    if number:
        return float(number.group(1))
    return default
