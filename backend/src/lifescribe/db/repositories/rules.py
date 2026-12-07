"""Repository for user-defined saved classification rules."""

from __future__ import annotations

import json
import uuid
from typing import Any

from lifescribe.config import utc_now_iso
from lifescribe.db.connection import Database


def _row_to_rule(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["conditions"] = json.loads(d.pop("conditions_json", "{}") or "{}")
    d["actions"] = json.loads(d.pop("actions_json", "{}") or "{}")
    d["enabled"] = bool(d.get("enabled", 1))
    return d


class RulesRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list_rules(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            if enabled_only:
                rows = conn.execute(
                    "SELECT * FROM classification_rules WHERE enabled = 1 ORDER BY priority ASC, created_at ASC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM classification_rules ORDER BY priority ASC, created_at ASC"
                ).fetchall()
            return [_row_to_rule(r) for r in rows]

    def get(self, rule_id: str) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM classification_rules WHERE id = ?", (rule_id,)).fetchone()
            return _row_to_rule(row) if row else None

    def create(
        self,
        *,
        name: str,
        conditions: dict[str, Any],
        actions: dict[str, Any],
        priority: int = 100,
        enabled: bool = True,
    ) -> dict[str, Any]:
        if not name.strip():
            raise ValueError("Rule name is required.")
        if not conditions:
            raise ValueError("Rule must define at least one condition.")
        if not actions:
            raise ValueError("Rule must define at least one action.")
        rule_id = uuid.uuid4().hex
        now = utc_now_iso()
        with self.db.write() as conn:
            conn.execute(
                """
                INSERT INTO classification_rules (
                    id, name, priority, enabled, conditions_json, actions_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rule_id,
                    name.strip(),
                    int(priority),
                    1 if enabled else 0,
                    json.dumps(conditions, ensure_ascii=False),
                    json.dumps(actions, ensure_ascii=False),
                    now,
                ),
            )
        return self.get(rule_id)  # type: ignore[return-value]

    def update(
        self,
        rule_id: str,
        *,
        name: str | None = None,
        priority: int | None = None,
        enabled: bool | None = None,
        conditions: dict[str, Any] | None = None,
        actions: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        current = self.get(rule_id)
        if not current:
            return None
        new_name = name.strip() if name is not None and name.strip() else current["name"]
        new_priority = int(priority) if priority is not None else current["priority"]
        new_enabled = enabled if enabled is not None else current["enabled"]
        new_conditions = conditions if conditions is not None else current["conditions"]
        new_actions = actions if actions is not None else current["actions"]
        with self.db.write() as conn:
            conn.execute(
                """
                UPDATE classification_rules
                SET name = ?, priority = ?, enabled = ?, conditions_json = ?, actions_json = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    new_priority,
                    1 if new_enabled else 0,
                    json.dumps(new_conditions, ensure_ascii=False),
                    json.dumps(new_actions, ensure_ascii=False),
                    rule_id,
                ),
            )
        return self.get(rule_id)

    def delete(self, rule_id: str) -> bool:
        with self.db.write() as conn:
            cur = conn.execute("DELETE FROM classification_rules WHERE id = ?", (rule_id,))
            return cur.rowcount > 0
