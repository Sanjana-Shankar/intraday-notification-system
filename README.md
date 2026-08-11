# Intraday Notification System

End-to-end intraday operations notification system for queue, adherence, and agent-state events.

The frontend is Next.js + React. The backend is Python + FastAPI with SQLite for local persistence. Rules can be created from Gemini-backed natural language interpretation, deterministic fallback parsing, templates, or structured form controls.

## What Is Built

- Queue dashboard sourced from `events.jsonl`
- Natural-language interpretation endpoint: `POST /rules/interpret`
- Gemini structured-output integration with deterministic fallback
- Structured rule confirmation before saving
- Template rules for backlog, SLA breach, adherence, and long calls
- Generic rules table with JSON scope and condition payloads
- Indexed rule matching by event type and entity instead of every event x every rule
- Queue, adherence, and agent-state evaluators
- Alert state machine with alerting, cooldown, and resolved behavior
- Notification router with console/API notification persistence
- `processed_events` idempotency table to skip duplicate event ids
- Per-role duplicate prompt prevention so the same session cannot create the same natural-language alert twice
- CRUD APIs for rules
- JSONL stream replay for demo/testing

## Run Locally

Backend:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`.

## Gemini Setup

The app works without an API key by using deterministic parsing. To enable LLM interpretation:

```bash
export GEMINI_API_KEY="your_key_here"
export GEMINI_MODEL="gemini-3.6-flash"
```

Then restart the backend. The UI defaults to “Gemini with fallback.” If Gemini is unavailable or returns an invalid rule, the backend falls back to deterministic parsing and returns a note explaining that.

Gemini is only used to convert a user prompt into a structured rule. It is not used to decide whether live events trigger alerts.

## Workflow

1. Select a role before entering the console:
   - Agent
   - Team lead
   - Head of support
2. Team leads must select the queue/team they lead.
3. Review queues discovered from `events.jsonl`.
4. Create a rule in one of three ways:
   - Natural language: `Tell me when tier_2 has more than 7 tickets waiting`
   - Template: Queue backlog, SLA breached, out of adherence, long call
   - Structured controls: choose event type, scope, metric, operator, threshold, cooldown
5. Confirm the interpreted/structured rule.
6. When a natural-language prompt rule is saved, the backend first checks whether the same role/session already has an equivalent prompt-created rule.
7. New rules are immediately backfilled against `events.jsonl` so they can alert on already-observed events.
8. Run `Process JSONL`.
9. The backend reads the event stream in timestamp order.
10. Each event is matched against an indexed subset of rules.
11. Matching rules are evaluated deterministically.
12. Alert state transitions decide whether to notify, suppress, or resolve.
13. Notifications are stored and shown in the dashboard.
14. Replaying duplicate event ids is skipped through `processed_events`.

## Role Permissions

- Agents can create adherence rules only. Queue rules are rejected with a permissions error.
- Team leads can create queue rules only for the selected queue/team. Other queues are rejected.
- Team leads can also create adherence and long-call rules for agents associated with their selected queue.
- Head of support can create queue rules across queues and agent/adherence oversight rules across all agents.
- Head of support notifications are summaries unless the queue state is urgent. Urgent queue states include a fuller situation description.
- Head of support can create an `urgent_not_handled` rule to detect when urgent queue work is not being handled.

## SLA Rules

Team leads and heads of support can create SLA rules for queue snapshots.

- `sla_breached`: true when `longest_wait_sec > sla_target_sec`
- `sla_at_risk`: true when `longest_wait_sec` is at least 80% of `sla_target_sec` but has not exceeded it yet
- `urgent_not_handled`: true when a queue has waiting tickets, no available agents, and is at or near SLA pressure

Prompts like `notify me when billing breaches SLA` are interpreted as a queue rule using the derived `sla_breached` metric.

## API Surface

- `GET /users`
- `GET /queues`
- `GET /templates`
- `POST /rules/interpret`
- `POST /rules`
- `POST /rules/from-prompt`
- `GET /rules`
- `PATCH /rules/{rule_id}`
- `DELETE /rules/{rule_id}`
- `POST /events`
- `GET /alerts`
- `GET /notifications`
- `POST /demo/reset`
- `POST /demo/run`
- `POST /demo/replay-duplicates`

## Backend Modules

- `event_source.py`: JSONL reader, normalization, queue summaries
- `parser.py`: Gemini/deterministic rule interpretation
- `repositories.py`: users, rules, alerts, notifications, processed events
- `rule_index.py`: efficient event-to-rule matching
- `evaluation.py`: queue, adherence, and state evaluators
- `alerts.py`: alert state machine
- `notifications.py`: notification routing
- `templates.py`: product templates
- `engine.py`: idempotent event processing orchestration

## Noise Handling

The system avoids noisy repeated notifications with duplicate-rule checks and alert instances keyed by `(rule_id, entity_key)`.

Prompt-created rule creation compares the normalized event type, scope, and condition within the current role session. That means the same team lead cannot save two prompt-created copies of `billing tickets_waiting > 20`, even if the second prompt uses a different display name. Template options shown in the UI do not count as duplicates unless they are actually saved, and older structured/template rules do not block a user from trying the equivalent natural-language prompt. A head-of-support rule with the same condition is allowed because it belongs to a different role session and has different routing semantics.

- First true condition: create alert and notify.
- Still true while alerting: suppress duplicate notifications.
- Condition false: move alert to cooldown.
- True during cooldown: suppress.
- True after cooldown: create a new alert and notify.

This turns a burst of repeated queue snapshots into one useful notification.

## Efficient Evaluation

The evaluator does not scan every rule for every event. Rules are indexed by:

- event type
- queue id
- agent id
- wildcard scope

For example, a `queue_snapshot` for `tier_2` checks only `tier_2` queue rules and wildcard queue rules.

## Idempotency

Every event with an `event_id` is recorded in `processed_events`. If the same event id is delivered again, the backend skips it and returns `skipped_duplicate: true`.

Newly-created rules are a deliberate exception: the backend backfills only that new rule against `events.jsonl` without using the global processed-event gate. This lets the system support multiple rules over the same historical stream while still keeping duplicate live event delivery idempotent.

## Design Note

LLMs are useful for rule authoring, not alert execution. After interpretation, rules are saved as structured JSON and evaluated with ordinary deterministic code. That keeps alerts explainable, auditable, cheap, and fast.
