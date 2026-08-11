"use client";

import {
  AlertCircle,
  Bell,
  CheckCircle2,
  ClipboardList,
  ListFilter,
  Play,
  RefreshCcw,
  Save,
  Sparkles,
  Trash2,
} from "lucide-react";
import { FormEvent, useEffect, useMemo, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";

type Scope = {
  queue_ids: string[];
  agent_ids: string[];
  states: string[];
  wildcard: boolean;
};

type Condition = {
  field: string;
  operator: "gt" | "gte" | "lt" | "lte" | "eq";
  value: number;
};

type RuleCreate = {
  name: string;
  event_type: "queue_snapshot" | "adherence_check" | "agent_state_change";
  scope: Scope;
  condition: Condition;
  cooldown_sec: number;
  recipient_ids: string[];
  enabled: boolean;
  source: "prompt" | "template" | "structured";
  created_by: string;
  user_context?: UserContext | null;
};

type UserContext = {
  role: "agent" | "team_lead" | "head_of_support";
  team_queue_id?: string | null;
  agent_id?: string | null;
};

type Rule = RuleCreate & {
  id: string;
  created_role: string | null;
  created_team_queue_id: string | null;
  created_at: string;
  updated_at: string;
};

type AlertInstance = {
  id: string;
  rule_id: string;
  entity_key: string;
  status: "alerting" | "cooldown" | "resolved";
  started_at: string;
  resolved_at: string | null;
  cooldown_until: string | null;
  last_event: Record<string, unknown>;
};

type Notification = {
  id: string;
  title: string;
  message: string;
  recipient_id: string;
  channel: "console" | "api";
  created_at: string;
  event: Record<string, unknown>;
};

type QueueSummary = {
  queue_id: string;
  event_count: number;
  queue_snapshot_count: number;
  agent_event_count: number;
  max_tickets_waiting: number;
  max_longest_wait_sec: number;
  latest_snapshot: Record<string, unknown> | null;
};

type AgentSummary = {
  agent_id: string;
  queue_ids: string[];
  event_count: number;
  adherence_event_count: number;
  state_change_count: number;
  last_seen_at: string | null;
};

type RuleTemplate = {
  id: string;
  title: string;
  description: string;
  rule: RuleCreate;
};

type InterpretResponse = {
  interpreted_rule: RuleCreate;
  provider: string;
  used_llm: boolean;
  notes: string;
};

type DashboardData = {
  rules: Rule[];
  alerts: AlertInstance[];
  notifications: Notification[];
  queues: QueueSummary[];
  templates: RuleTemplate[];
  agents: AgentSummary[];
};

const defaultPrompt = "Tell me when billing has more than 20 tickets waiting";
const queueMetrics = [
  "tickets_waiting",
  "longest_wait_sec",
  "sla_breached",
  "sla_at_risk",
  "agents_available",
  "agents_on_call",
  "volume_last_15m",
  "volume_forecast_next_15m",
];

export default function Home() {
  const [userContext, setUserContext] = useState<UserContext | null>(null);
  const [prompt, setPrompt] = useState(defaultPrompt);
  const [provider, setProvider] = useState<"gemini" | "deterministic">("gemini");
  const [draft, setDraft] = useState<RuleCreate | null>(null);
  const [structuredRule, setStructuredRule] = useState<RuleCreate>(defaultStructuredRule());
  const [data, setData] = useState<DashboardData>({
    rules: [],
    alerts: [],
    notifications: [],
    queues: [],
    templates: [],
    agents: [],
  });
  const [message, setMessage] = useState("Interpret a prompt, choose a template, or build a rule manually.");
  const [isBusy, setIsBusy] = useState(false);

  const displayedRules = useMemo(
    () => data.rules.filter((rule) => ruleBelongsToContext(rule, userContext)),
    [data.rules, userContext],
  );
  const displayedRuleIds = useMemo(() => new Set(displayedRules.map((rule) => rule.id)), [displayedRules]);
  const displayedAlerts = useMemo(
    () => data.alerts.filter((alert) => displayedRuleIds.has(alert.rule_id)),
    [data.alerts, displayedRuleIds],
  );
  const displayedNotifications = useMemo(
    () => data.notifications.filter((notification) => notificationBelongsToContext(notification, userContext)),
    [data.notifications, userContext],
  );

  async function refresh() {
    const [rules, alerts, notifications, queues, templates, agents] = await Promise.all([
      api<Rule[]>("/rules"),
      api<AlertInstance[]>("/alerts"),
      api<Notification[]>("/notifications"),
      api<QueueSummary[]>("/queues"),
      api<RuleTemplate[]>("/templates"),
      api<AgentSummary[]>("/agents"),
    ]);
    setData({ rules, alerts, notifications, queues, templates, agents });
  }

  useEffect(() => {
    refresh().catch(() => {
      setMessage("Start the Python backend on port 8000 to load the dashboard.");
    });
  }, []);

  if (!userContext) {
    return (
      <Landing
        queues={data.queues}
        onContinue={(context) => {
          setUserContext(context);
          setPrompt(defaultPromptForContext(context));
          setStructuredRule(defaultStructuredRule(context));
          setMessage("Role selected. Create a rule for your notification scope.");
        }}
      />
    );
  }

  const currentUserContext = userContext;

  async function interpretPrompt(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setIsBusy(true);
    try {
      const response = await api<InterpretResponse>("/rules/interpret", {
        method: "POST",
        body: JSON.stringify({ prompt, provider, user_context: currentUserContext }),
      });
      const interpretedRule = { ...response.interpreted_rule, source: "prompt" as const };
      setDraft(interpretedRule);
      setStructuredRule(interpretedRule);
      setMessage(
        `${response.used_llm ? "LLM" : "Deterministic"} interpretation ready. ${response.notes}`,
      );
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not interpret the prompt.");
    } finally {
      setIsBusy(false);
    }
  }

  async function saveRule(rule: RuleCreate) {
    setIsBusy(true);
    try {
      await api<Rule>("/rules", {
        method: "POST",
        body: JSON.stringify({ ...rule, user_context: currentUserContext }),
      });
      setDraft(null);
      await refresh();
      setMessage("Rule saved and backfilled against events.jsonl. Run the stream anytime for new live/replayed events.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not save the rule.");
    } finally {
      setIsBusy(false);
    }
  }

  async function deleteRule(ruleId: string) {
    setIsBusy(true);
    try {
      await api(`/rules/${ruleId}`, { method: "DELETE" });
      await refresh();
      setMessage("Rule deleted.");
    } finally {
      setIsBusy(false);
    }
  }

  async function runDemo() {
    setIsBusy(true);
    try {
      const result = await api<{ skipped_duplicates: number }>("/demo/run", { method: "POST" });
      await refresh();
      setMessage(`JSONL stream processed. Duplicate skips in this run: ${result.skipped_duplicates}.`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not run the stream.");
    } finally {
      setIsBusy(false);
    }
  }

  async function replayDuplicates() {
    setIsBusy(true);
    try {
      const result = await api<{ attempted: number; skipped_duplicates: number }>("/demo/replay-duplicates", {
        method: "POST",
      });
      await refresh();
      setMessage(`Replayed ${result.attempted} events; ${result.skipped_duplicates} were skipped by idempotency.`);
    } finally {
      setIsBusy(false);
    }
  }

  async function resetDemo() {
    setIsBusy(true);
    try {
      await api("/demo/reset", { method: "POST" });
      setDraft(null);
      await refresh();
      setMessage("Workspace reset.");
    } finally {
      setIsBusy(false);
    }
  }

  function selectQueueForPrompt(queue: QueueSummary) {
    if (currentUserContext.role === "agent") {
      setMessage("Do not have permissions or not in the right role only team leads/head of support can support this.");
      return;
    }
    if (currentUserContext.role === "team_lead" && queue.queue_id !== currentUserContext.team_queue_id) {
      setMessage("don't have access to this queue");
      return;
    }
    const threshold = Math.max(0, queue.max_tickets_waiting - 1);
    setPrompt(`Tell me when ${queue.queue_id} has more than ${threshold} tickets waiting`);
  }

  return (
    <main className="shell">
      <section className="topbar">
        <div>
          <p className="eyebrow">Notification console</p>
          <h1>Intraday Notifications</h1>
          <p className="role-line">{roleLabel(userContext)}</p>
        </div>
        <div className="status-pill">
          <Bell size={16} />
          <span>{displayedNotifications.length} notifications</span>
        </div>
      </section>

      <section className="workspace">
        <form className="rule-panel" onSubmit={interpretPrompt}>
          <div className="panel-heading">
            <Sparkles size={18} />
            <h2>Natural Language</h2>
          </div>
          <label htmlFor="prompt">Describe the rule</label>
          <textarea id="prompt" value={prompt} onChange={(event) => setPrompt(event.target.value)} rows={4} />
          <div className="controls two">
            <label htmlFor="provider">Interpreter</label>
            <select id="provider" value={provider} onChange={(event) => setProvider(event.target.value as typeof provider)}>
              <option value="gemini">Gemini with fallback</option>
              <option value="deterministic">Deterministic only</option>
            </select>
          </div>
          <div className="actions">
            <button type="submit" disabled={isBusy}>
              <Sparkles size={16} />
              Interpret
            </button>
            {draft ? (
              <button type="button" className="secondary" onClick={() => saveRule(draft)} disabled={isBusy}>
                <Save size={16} />
                Confirm Save
              </button>
            ) : null}
          </div>
          <p className="message">{message}</p>
        </form>

        <section className="summary-grid">
          <Metric label="Rules" value={displayedRules.length} />
          <Metric label="Active alerts" value={displayedAlerts.filter((alert) => alert.status === "alerting").length} />
          <Metric label="Sent alerts" value={displayedNotifications.length} />
        </section>
      </section>

      <section className="action-strip">
        <button type="button" onClick={runDemo} disabled={isBusy}>
          <Play size={16} />
          Process JSONL
        </button>
        <button type="button" className="secondary" onClick={replayDuplicates} disabled={isBusy}>
          <ClipboardList size={16} />
          Replay Duplicates
        </button>
        <button type="button" className="icon-button" onClick={resetDemo} disabled={isBusy} aria-label="Reset">
          <RefreshCcw size={16} />
        </button>
      </section>

      {userContext.role !== "agent" ? (
        <section className="queue-dashboard">
          <div className="panel-heading">
            <ListFilter size={18} />
            <h2>Queues From events.jsonl</h2>
          </div>
          <div className="queue-grid">
            {visibleQueues(data.queues, userContext).map((queue) => (
              <button className="queue-card" key={queue.queue_id} type="button" onClick={() => selectQueueForPrompt(queue)}>
                <span>{queue.queue_id}</span>
                <strong>{snapshotMetric(queue, "tickets_waiting")}</strong>
                <small>max {queue.max_tickets_waiting} / {queue.queue_snapshot_count} snapshots</small>
              </button>
            ))}
          </div>
        </section>
      ) : null}

      <section className="templates">
        <div className="panel-heading">
          <ClipboardList size={18} />
          <h2>Templates</h2>
        </div>
        <div className="template-grid">
          {visibleTemplates(data.templates, userContext).map((template) => (
            <button
              className="template-card"
              key={template.id}
              type="button"
              onClick={() => {
                const scopedRule = scopeRuleForContext(template.rule, userContext);
                setDraft(scopedRule);
                setStructuredRule(scopedRule);
                setMessage(`${template.title} loaded. Confirm or edit the structured controls.`);
              }}
            >
              <strong>{template.title}</strong>
              <span>{template.description}</span>
            </button>
          ))}
        </div>
      </section>

      <section className="structured-rule">
        <div className="panel-heading">
          <CheckCircle2 size={18} />
          <h2>Structured Controls</h2>
        </div>
        <StructuredBuilder
          rule={structuredRule}
          queues={data.queues}
          agents={data.agents}
          userContext={userContext}
          onChange={(nextRule) => {
            setStructuredRule(nextRule);
            setDraft(nextRule);
          }}
        />
        <div className="actions">
          <button type="button" onClick={() => saveRule(structuredRule)} disabled={isBusy}>
            <Save size={16} />
            Save Structured Rule
          </button>
        </div>
      </section>

      <section className="lists">
        <Timeline title="Rules" empty="No rules yet.">
          {displayedRules.map((rule) => (
            <article className="incident" key={rule.id}>
              <CheckCircle2 size={18} />
              <div>
                <h3>{rule.name}</h3>
                <p>
                  {rule.event_type} / {rule.condition.field} {rule.condition.operator} {rule.condition.value}
                </p>
                <button className="small-danger" type="button" onClick={() => deleteRule(rule.id)} disabled={isBusy}>
                  <Trash2 size={14} />
                  Delete
                </button>
              </div>
            </article>
          ))}
        </Timeline>

        <Timeline title="Notifications" empty="No notifications yet.">
          {displayedNotifications.map((notification) => (
            <article className="notification" key={notification.id}>
              <div className="severity critical" />
              <div>
                <h3>{notification.title}</h3>
                <p>{notification.message}</p>
                <time>
                  {notification.recipient_id} / {formatTime(notification.created_at)}
                </time>
              </div>
            </article>
          ))}
        </Timeline>

        <Timeline title="Alerts" empty="No alert state yet.">
          {displayedAlerts.map((alert) => (
            <article className="incident" key={alert.id}>
              <AlertCircle size={18} />
              <div>
                <h3>{alert.entity_key}</h3>
                <p>
                  {alert.status}
                  {alert.cooldown_until ? ` until ${formatTime(alert.cooldown_until)}` : ""}
                </p>
                <code>{JSON.stringify(alert.last_event)}</code>
              </div>
            </article>
          ))}
        </Timeline>
      </section>
    </main>
  );
}

function StructuredBuilder({
  rule,
  queues,
  agents,
  userContext,
  onChange,
}: {
  rule: RuleCreate;
  queues: QueueSummary[];
  agents: AgentSummary[];
  userContext: UserContext;
  onChange: (rule: RuleCreate) => void;
}) {
  const queueId = rule.scope.queue_ids[0] ?? queues[0]?.queue_id ?? "billing";
  const update = (patch: Partial<RuleCreate>) => onChange({ ...rule, ...patch });
  const updateScope = (scope: Partial<Scope>) => update({ scope: { ...rule.scope, ...scope } });
  const updateCondition = (condition: Partial<Condition>) =>
    update({ condition: { ...rule.condition, ...condition } });

  return (
    <div className="builder-grid">
      <label>
        Name
        <input value={rule.name} onChange={(event) => update({ name: event.target.value })} />
      </label>
      <label>
        Event type
        <select
          value={rule.event_type}
          onChange={(event) => {
            const eventType = event.target.value as RuleCreate["event_type"];
            update({
              event_type: eventType,
              scope:
                eventType === "queue_snapshot"
                  ? { queue_ids: [queueId], agent_ids: [], states: [], wildcard: false }
                  : { queue_ids: [], agent_ids: [], states: eventType === "agent_state_change" ? ["on_call"] : [], wildcard: true },
              condition:
                eventType === "adherence_check"
                  ? { field: "violation_duration_sec", operator: "gt", value: 600 }
                  : eventType === "agent_state_change"
                    ? { field: "previous_state_duration_sec", operator: "gt", value: 2700 }
                    : { field: "tickets_waiting", operator: "gt", value: 20 },
            });
          }}
        >
          {allowedEventTypes(userContext).map((eventType) => (
            <option key={eventType} value={eventType}>
              {eventTypeLabel(eventType)}
            </option>
          ))}
        </select>
      </label>
      {rule.event_type === "queue_snapshot" ? (
        <label>
          Queue
          <select value={queueId} onChange={(event) => updateScope({ queue_ids: [event.target.value] })}>
            {visibleQueues(queues, userContext).map((queue) => (
              <option key={queue.queue_id} value={queue.queue_id}>
                {queue.queue_id}
              </option>
            ))}
          </select>
        </label>
      ) : null}
      {rule.event_type !== "queue_snapshot" && userContext.role !== "agent" ? (
        <label>
          Agent scope
          <select
            value={rule.scope.agent_ids[0] ?? ""}
            onChange={(event) =>
              updateScope({
                agent_ids: event.target.value ? [event.target.value] : [],
                wildcard: !event.target.value && userContext.role === "head_of_support",
              })
            }
          >
            <option value="">All allowed agents</option>
            {visibleAgents(agents, userContext).map((agent) => (
              <option key={agent.agent_id} value={agent.agent_id}>
                {agent.agent_id}
              </option>
            ))}
          </select>
        </label>
      ) : null}
      <label>
        Metric
        <select value={rule.condition.field} onChange={(event) => updateCondition({ field: event.target.value })}>
          {(rule.event_type === "queue_snapshot"
            ? queueMetrics
            : rule.event_type === "adherence_check"
              ? ["violation_duration_sec"]
              : ["previous_state_duration_sec"]
          ).map((metric) => (
            <option key={metric} value={metric}>
              {metric}
            </option>
          ))}
        </select>
      </label>
      <label>
        Operator
        <select value={rule.condition.operator} onChange={(event) => updateCondition({ operator: event.target.value as Condition["operator"] })}>
          <option value="gt">greater than</option>
          <option value="gte">at least</option>
          <option value="lt">less than</option>
          <option value="lte">at most</option>
          <option value="eq">equals</option>
        </select>
      </label>
      <label>
        Threshold
        <input type="number" value={rule.condition.value} onChange={(event) => updateCondition({ value: Number(event.target.value) })} />
      </label>
      <label>
        Cooldown seconds
        <input type="number" value={rule.cooldown_sec} onChange={(event) => update({ cooldown_sec: Number(event.target.value) })} />
      </label>
    </div>
  );
}

function defaultStructuredRule(context?: UserContext): RuleCreate {
  if (context?.role === "agent") {
    return {
      name: "Out of adherence",
      event_type: "adherence_check",
      scope: { queue_ids: [], agent_ids: [], states: [], wildcard: true },
      condition: { field: "violation_duration_sec", operator: "gte", value: 600 },
      cooldown_sec: 900,
      recipient_ids: ["agent"],
      enabled: true,
      source: "structured",
      created_by: "agent",
    };
  }

  const queueId = context?.role === "team_lead" ? context.team_queue_id ?? "billing" : "billing";
  return {
    name: `${queueId} backlog`,
    event_type: "queue_snapshot",
    scope: { queue_ids: [queueId], agent_ids: [], states: [], wildcard: false },
    condition: { field: "tickets_waiting", operator: "gt", value: 20 },
    cooldown_sec: 900,
    recipient_ids: [context?.role === "head_of_support" ? "head_of_support" : `team_lead:${queueId}`],
    enabled: true,
    source: "structured",
    created_by: context?.role === "head_of_support" ? "head_of_support" : `team_lead:${queueId}`,
  };
}

function Landing({
  queues,
  onContinue,
}: {
  queues: QueueSummary[];
  onContinue: (context: UserContext) => void;
}) {
  const [role, setRole] = useState<UserContext["role"]>("team_lead");
  const [teamQueueId, setTeamQueueId] = useState("");

  const selectedTeam = teamQueueId || queues[0]?.queue_id || "billing";

  return (
    <main className="shell landing-shell">
      <section className="landing-panel">
        <p className="eyebrow">Before the console</p>
        <h1>Choose Your Role</h1>
        <div className="role-grid">
          {(["agent", "team_lead", "head_of_support"] as const).map((item) => (
            <button
              className={`role-card ${role === item ? "selected" : ""}`}
              key={item}
              type="button"
              onClick={() => setRole(item)}
            >
              <strong>{roleName(item)}</strong>
              <span>{roleDescription(item)}</span>
            </button>
          ))}
        </div>
        {role === "team_lead" ? (
          <label className="team-picker">
            Team queue
            <select value={selectedTeam} onChange={(event) => setTeamQueueId(event.target.value)}>
              {queues.map((queue) => (
                <option key={queue.queue_id} value={queue.queue_id}>
                  {queue.queue_id}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        <button
          type="button"
          onClick={() =>
            onContinue({
              role,
              team_queue_id: role === "team_lead" ? selectedTeam : null,
              agent_id: role === "agent" ? null : null,
            })
          }
        >
          Continue
        </button>
      </section>
    </main>
  );
}

function visibleQueues(queues: QueueSummary[], context: UserContext) {
  if (context.role === "team_lead") {
    return queues.filter((queue) => queue.queue_id === context.team_queue_id);
  }
  return queues;
}

function visibleTemplates(templates: RuleTemplate[], context: UserContext) {
  if (context.role === "agent") {
    return templates.filter((template) => template.rule.event_type === "adherence_check");
  }
  if (context.role === "team_lead") {
    return templates.filter((template) =>
      ["queue_snapshot", "adherence_check", "agent_state_change"].includes(template.rule.event_type),
    );
  }
  return templates;
}

function scopeRuleForContext(rule: RuleCreate, context: UserContext): RuleCreate {
  const nextRule: RuleCreate = {
    ...rule,
    scope: { ...rule.scope },
    condition: { ...rule.condition },
    user_context: context,
  };

  if (context.role === "agent") {
    return {
      ...nextRule,
      name: "Out of adherence",
      event_type: "adherence_check",
      scope: { queue_ids: [], agent_ids: [], states: [], wildcard: true },
      condition: { field: "violation_duration_sec", operator: "gte", value: 600 },
      recipient_ids: ["agent"],
      created_by: "agent",
    };
  }

  if (context.role === "team_lead") {
    return {
      ...nextRule,
      scope: {
        ...nextRule.scope,
        queue_ids: [context.team_queue_id ?? "billing"],
        wildcard: false,
      },
      recipient_ids: [`team_lead:${context.team_queue_id ?? "billing"}`],
      created_by: `team_lead:${context.team_queue_id ?? "billing"}`,
    };
  }

  return {
    ...nextRule,
    recipient_ids: ["head_of_support"],
    created_by: "head_of_support",
  };
}

function allowedEventTypes(context: UserContext): RuleCreate["event_type"][] {
  if (context.role === "agent") {
    return ["adherence_check"];
  }
  if (context.role === "team_lead") {
    return ["queue_snapshot", "adherence_check", "agent_state_change"];
  }
  return ["queue_snapshot", "adherence_check", "agent_state_change"];
}

function eventTypeLabel(eventType: RuleCreate["event_type"]) {
  if (eventType === "queue_snapshot") return "Queue snapshot";
  if (eventType === "adherence_check") return "Adherence check";
  return "Agent state change";
}

function roleName(role: UserContext["role"]) {
  if (role === "agent") return "Agent";
  if (role === "team_lead") return "Team lead";
  return "Head of support";
}

function roleDescription(role: UserContext["role"]) {
  if (role === "agent") return "Adherence notifications for yourself.";
  if (role === "team_lead") return "Queue and agent notifications for one team queue.";
  return "Full support-scene oversight across queues, team leads, and agents.";
}

function roleLabel(context: UserContext) {
  if (context.role === "team_lead") return `Team lead / ${context.team_queue_id}`;
  return roleName(context.role);
}

function defaultPromptForContext(context: UserContext) {
  if (context.role === "agent") return "Notify me when I have been out of adherence for more than 10 minutes";
  if (context.role === "team_lead") {
    return `Tell me when ${context.team_queue_id ?? "billing"} has more than 20 tickets waiting`;
  }
  return "Tell me if any agents have been on a single call for over 45 minutes";
}

function visibleAgents(agents: AgentSummary[], context: UserContext) {
  if (context.role === "team_lead") {
    return agents.filter((agent) => agent.queue_ids.includes(context.team_queue_id ?? ""));
  }
  return agents;
}

function ruleBelongsToContext(rule: Rule, context: UserContext | null) {
  if (!context) return false;
  if (context.role === "agent") return rule.created_role === "agent" || rule.created_by === "agent";
  if (context.role === "team_lead") {
    return (
      rule.created_role === "team_lead" &&
      rule.created_team_queue_id === context.team_queue_id
    ) || rule.created_by === `team_lead:${context.team_queue_id}`;
  }
  return rule.created_role === "head_of_support" || rule.created_by === "head_of_support";
}

function notificationBelongsToContext(notification: Notification, context: UserContext | null) {
  if (!context) return false;
  if (context.role === "agent") return notification.recipient_id === "agent";
  if (context.role === "team_lead") return notification.recipient_id === `team_lead:${context.team_queue_id}`;
  return notification.recipient_id === "head_of_support";
}

function Metric({ label, value }: { label: string; value: number }) {
  return (
    <div className="metric">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function snapshotMetric(queue: QueueSummary, field: string) {
  const value = queue.latest_snapshot?.[field];
  return typeof value === "number" || typeof value === "string" ? value : "n/a";
}

function Timeline({ title, empty, children }: { title: string; empty: string; children: React.ReactNode }) {
  const hasChildren = Array.isArray(children) ? children.length > 0 : Boolean(children);
  return (
    <section className="timeline">
      <h2>{title}</h2>
      {hasChildren ? children : <p className="empty">{empty}</p>}
    </section>
  );
}

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    const detail = error?.detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : detail
          ? JSON.stringify(detail)
          : `Request failed: ${response.status}`,
    );
  }
  return response.json();
}

function formatTime(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    hour: "numeric",
    minute: "2-digit",
    second: "2-digit",
  }).format(new Date(value));
}
