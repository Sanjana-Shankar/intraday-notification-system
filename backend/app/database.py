from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "intraday.db"


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with connect() as conn:
        if _needs_rebuild(conn):
            _drop_app_tables(conn)
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                role TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS rules (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                event_type TEXT NOT NULL,
                scope_json TEXT NOT NULL,
                condition_json TEXT NOT NULL,
                cooldown_sec INTEGER NOT NULL,
                enabled INTEGER NOT NULL,
                source TEXT NOT NULL DEFAULT 'structured',
                recipient_ids_json TEXT NOT NULL,
                created_by TEXT NOT NULL,
                created_role TEXT,
                created_team_queue_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(created_by) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS alert_instances (
                id TEXT PRIMARY KEY,
                rule_id TEXT NOT NULL,
                entity_key TEXT NOT NULL,
                status TEXT NOT NULL,
                started_at TEXT NOT NULL,
                resolved_at TEXT,
                cooldown_until TEXT,
                last_notification_at TEXT,
                last_event TEXT NOT NULL,
                FOREIGN KEY(rule_id) REFERENCES rules(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS notifications (
                id TEXT PRIMARY KEY,
                rule_id TEXT NOT NULL,
                alert_instance_id TEXT NOT NULL,
                recipient_id TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                channel TEXT NOT NULL,
                event TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(rule_id) REFERENCES rules(id) ON DELETE CASCADE,
                FOREIGN KEY(alert_instance_id) REFERENCES alert_instances(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS processed_events (
                event_id TEXT PRIMARY KEY,
                processed_at TEXT NOT NULL
            );
            """
        )
        conn.executemany(
            "INSERT OR IGNORE INTO users (id, name, role) VALUES (?, ?, ?)",
            [
                ("me", "Demo Team Lead", "team_lead"),
                ("ops", "Operations Manager", "team_lead"),
                ("head_support", "Head of Support", "head_of_support"),
            ],
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_rules_event_type ON rules(event_type, enabled)")
        _ensure_column(conn, "rules", "created_role", "TEXT")
        _ensure_column(conn, "rules", "created_team_queue_id", "TEXT")
        _ensure_column(conn, "rules", "source", "TEXT NOT NULL DEFAULT 'structured'")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_alert_instances_rule_entity "
            "ON alert_instances(rule_id, entity_key, started_at)"
        )


def _needs_rebuild(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'rules'"
    ).fetchone()
    if not row:
        return False
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(rules)").fetchall()}
    return "scope_json" not in columns


def _drop_app_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        DROP TABLE IF EXISTS notifications;
        DROP TABLE IF EXISTS incidents;
        DROP TABLE IF EXISTS alert_instances;
        DROP TABLE IF EXISTS processed_events;
        DROP TABLE IF EXISTS rules;
        DROP TABLE IF EXISTS users;
        """
    )


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def row_to_user(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


def row_to_rule(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["scope"] = json.loads(item.pop("scope_json"))
    item["condition"] = json.loads(item.pop("condition_json"))
    item["recipient_ids"] = json.loads(item.pop("recipient_ids_json"))
    item["enabled"] = bool(item["enabled"])
    item["source"] = item.get("source") or "structured"
    return item


def row_to_alert(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["last_event"] = json.loads(item["last_event"])
    return item


def row_to_notification(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["event"] = json.loads(item["event"])
    return item
