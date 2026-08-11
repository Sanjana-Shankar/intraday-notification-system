from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .database import connect, init_db
from .engine import backfill_rule_from_jsonl, process_event
from .event_source import agent_summaries, all_events, queue_ids_from_events, queue_summaries
from .parser import interpret_rule_prompt
from .permissions import apply_role_permissions
from .repositories import (
    AlertRepository,
    DuplicateRuleError,
    NotificationRepository,
    ProcessedEventRepository,
    RuleRepository,
    UserRepository,
)
from .schemas import (
    AlertInstance,
    AgentSummary,
    CreateRuleFromPromptRequest,
    DemoRunResponse,
    EventIngestResponse,
    InterpretRuleRequest,
    InterpretRuleResponse,
    IntradayEvent,
    Notification,
    QueueSummary,
    Rule,
    RuleCreate,
    RulePatch,
    RuleTemplate,
    User,
)
from .templates import list_templates

app = FastAPI(title="Intraday Notification System")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup() -> None:
    init_db()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/users", response_model=list[User])
def get_users() -> list[dict]:
    with connect() as conn:
        return UserRepository(conn).list()


@app.get("/queues", response_model=list[QueueSummary])
def get_queues() -> list[dict]:
    return queue_summaries()


@app.get("/agents", response_model=list[AgentSummary])
def get_agents() -> list[dict]:
    return agent_summaries()


@app.get("/templates", response_model=list[RuleTemplate])
def get_templates() -> list[RuleTemplate]:
    return list_templates()


@app.post("/rules/interpret", response_model=InterpretRuleResponse)
def interpret_rule(payload: InterpretRuleRequest) -> InterpretRuleResponse:
    interpreted = interpret_rule_prompt(
        payload.prompt,
        queue_ids_from_events(),
        payload.provider,
        payload.user_context,
    )
    interpreted.interpreted_rule = apply_role_permissions(
        interpreted.interpreted_rule,
        payload.user_context,
    )
    return interpreted


@app.post("/rules/from-prompt", response_model=Rule)
def create_rule_from_prompt(payload: CreateRuleFromPromptRequest) -> dict:
    with connect() as conn:
        try:
            interpreted = interpret_rule_prompt(
                payload.prompt,
                queue_ids_from_events(),
                payload.provider,
                payload.user_context,
            )
            rule = interpreted.interpreted_rule
            rule.cooldown_sec = payload.cooldown_sec
            rule.recipient_ids = payload.recipient_ids
            rule.created_by = payload.created_by
            rule.source = "prompt"
            rule = apply_role_permissions(rule, payload.user_context)
            created_rule = RuleRepository(conn).create(rule)
            backfill_rule_from_jsonl(conn, created_rule)
            return created_rule
        except HTTPException:
            raise
        except DuplicateRuleError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/rules", response_model=Rule)
def create_rule(payload: RuleCreate) -> dict:
    with connect() as conn:
        try:
            payload = apply_role_permissions(payload, payload.user_context)
            created_rule = RuleRepository(conn).create(payload)
            backfill_rule_from_jsonl(conn, created_rule)
            return created_rule
        except HTTPException:
            raise
        except DuplicateRuleError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/rules", response_model=list[Rule])
def get_rules() -> list[dict]:
    with connect() as conn:
        return RuleRepository(conn).list()


@app.patch("/rules/{rule_id}", response_model=Rule)
def patch_rule(rule_id: str, payload: RulePatch) -> dict:
    with connect() as conn:
        try:
            return RuleRepository(conn).patch(rule_id, payload)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Rule not found") from exc


@app.delete("/rules/{rule_id}")
def delete_rule(rule_id: str) -> dict[str, str]:
    with connect() as conn:
        RuleRepository(conn).delete(rule_id)
    return {"status": "deleted"}


@app.post("/events", response_model=EventIngestResponse)
def ingest_event(event: IntradayEvent) -> dict:
    payload = event.model_dump()
    payload["occurred_at"] = payload["occurred_at"] or datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        return process_event(conn, payload)


@app.get("/notifications", response_model=list[Notification])
def get_notifications() -> list[dict]:
    with connect() as conn:
        return NotificationRepository(conn).list()


@app.get("/alerts", response_model=list[AlertInstance])
def get_alerts() -> list[dict]:
    with connect() as conn:
        return AlertRepository(conn).list()


@app.get("/incidents", response_model=list[AlertInstance])
def get_incidents_alias() -> list[dict]:
    return get_alerts()


@app.post("/demo/reset")
def reset_demo() -> dict[str, str]:
    with connect() as conn:
        conn.execute("DELETE FROM notifications")
        conn.execute("DELETE FROM alert_instances")
        conn.execute("DELETE FROM processed_events")
        conn.execute("DELETE FROM rules")
    return {"status": "reset"}


@app.post("/demo/run", response_model=DemoRunResponse)
def run_demo() -> dict:
    events = [IntradayEvent(**event) for event in all_events()]
    skipped_duplicates = 0

    with connect() as conn:
        rules = RuleRepository(conn).list()
        if not rules:
            RuleRepository(conn).create(
                RuleCreate(
                    name="Billing backlog",
                    event_type="queue_snapshot",
                    scope={"queue_ids": ["billing"], "agent_ids": [], "states": [], "wildcard": False},
                    condition={"field": "tickets_waiting", "operator": "gt", "value": 20},
                    cooldown_sec=900,
                    recipient_ids=["me"],
                    created_by="me",
                )
            )

        for event in events:
            result = process_event(conn, event.model_dump())
            if result["skipped_duplicate"]:
                skipped_duplicates += 1

        notifications = NotificationRepository(conn).list()
        alerts = AlertRepository(conn).list()

    return {
        "processed_events": events,
        "notifications": notifications,
        "alerts": alerts,
        "skipped_duplicates": skipped_duplicates,
    }


@app.post("/demo/replay-duplicates")
def replay_duplicates() -> dict[str, int]:
    events = [IntradayEvent(**event) for event in all_events()]
    skipped = 0
    with connect() as conn:
        for event in events[:10]:
            result = process_event(conn, event.model_dump())
            if result["skipped_duplicate"]:
                skipped += 1
    return {"attempted": min(10, len(events)), "skipped_duplicates": skipped}
