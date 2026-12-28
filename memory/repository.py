"""Parameterized persistence and privacy boundary; no browser or LLM decisions."""

import json
from datetime import datetime, timezone
from uuid import uuid4

from .database import Database
from .privacy import TOOLS, PUBLIC_SELECTORS, safe_arguments, safe_error_category, safe_goal


def now():
    return datetime.now(timezone.utc).isoformat()


class MemoryRepository:
    def __init__(self, database=None):
        self.database = database if database is not None else Database()
        self.database.initialize()

    def create_task(self, goal):
        task_id, timestamp = str(uuid4()), now()
        # Arbitrary goal prose can contain passwords or copied form values.
        with self.database.transaction() as connection:
            connection.execute("""INSERT INTO tasks
                (task_id, goal, status, started_at, updated_at)
                VALUES (?, ?, ?, ?, ?)""",
                (task_id, safe_goal(goal), "running", timestamp, timestamp))
        return task_id

    def begin_action(self, task_id, iteration, tool_name, arguments):
        action_id, timestamp = str(uuid4()), now()
        with self.database.transaction() as connection:
            connection.execute("""INSERT INTO actions
                (action_id, task_id, iteration, tool_name, arguments,
                 execution_status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (action_id, task_id, iteration,
                 tool_name if tool_name in TOOLS else "unsupported",
                 json.dumps(safe_arguments(arguments)), "pending", timestamp))
            connection.execute("UPDATE tasks SET updated_at = ? WHERE task_id = ?",
                               (timestamp, task_id))
        return action_id

    def finish_action(self, action_id, status, error_category=None):
        if status not in {"succeeded", "failed", "denied", "invalid", "interrupted"}:
            raise ValueError("Unknown action status.")
        # Categories are application constants; never persist arbitrary exception text.
        error_category = safe_error_category(error_category)
        timestamp = now()
        with self.database.transaction() as connection:
            cursor = connection.execute("""UPDATE actions SET execution_status = ?,
                error_category = ?, finished_at = ? WHERE action_id = ?""",
                (status, error_category, timestamp, action_id))
            if cursor.rowcount != 1:
                raise ValueError("Action not found.")
            connection.execute("""UPDATE tasks SET updated_at = ? WHERE task_id =
                (SELECT task_id FROM actions WHERE action_id = ?)""", (timestamp, action_id))

    def finish_task(self, task_id, state):
        timestamp = now()
        # No page text, raw tool results, conversation, or model prose is stored.
        result = {"status": state.task_status, "iterations": state.iteration_count,
                  "executed_actions": len(state.action_history)}
        usage = {key: state.token_usage.get(key, 0) for key in
                 ("prompt_tokens", "completion_tokens", "total_tokens")}
        with self.database.transaction() as connection:
            cursor = connection.execute("""UPDATE tasks SET status = ?, updated_at = ?,
                finished_at = ?, api_calls = ?, token_usage = ?, latency_ms = ?,
                final_result = ? WHERE task_id = ?""",
                (state.task_status, timestamp, timestamp, state.api_calls,
                 json.dumps(usage), state.api_latency_ms,
                 json.dumps(result), task_id))
            if cursor.rowcount != 1:
                raise ValueError("Task not found.")

    def get_task(self, task_id):
        with self.database.transaction() as connection:
            row = connection.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            return dict(row) if row is not None else None

    def list_tasks(self, limit=20, offset=0):
        with self.database.transaction() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT * FROM tasks ORDER BY started_at DESC, task_id LIMIT ? OFFSET ?",
                (limit, offset))]

    def get_actions(self, task_id, limit=None, offset=0):
        with self.database.transaction() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT * FROM actions WHERE task_id = ? ORDER BY created_at, rowid LIMIT ? OFFSET ?",
                (task_id, -1 if limit is None else limit, offset))]
