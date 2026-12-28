"""PostgreSQL implementation of the existing redacted task/action contract."""

import json
from datetime import datetime
from uuid import uuid4

from .privacy import TOOLS, safe_arguments, safe_error_category, safe_goal
from .repository import now


def public_row(row):
    if row is None:
        return None
    # Preserve the SQLite contract: ISO timestamps, JSON strings, no internal ordinal.
    return {key: value.isoformat() if isinstance(value, datetime) else value
            for key, value in row.items() if key != "action_order"}


class PostgresRepository:
    def __init__(self, database):
        self.database = database
        database.initialize()

    def create_task(self, goal):
        task_id, timestamp = str(uuid4()), now()
        with self.database.transaction() as connection:
            connection.execute("""INSERT INTO tasks
                (task_id, goal, status, started_at, updated_at) VALUES (%s, %s, %s, %s, %s)""",
                (task_id, safe_goal(goal), "running", timestamp, timestamp))
        return task_id

    def begin_action(self, task_id, iteration, tool_name, arguments):
        action_id, timestamp = str(uuid4()), now()
        with self.database.transaction() as connection:
            connection.execute("""INSERT INTO actions
                (action_id, task_id, iteration, tool_name, arguments, execution_status, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (action_id, task_id, iteration, tool_name if tool_name in TOOLS else "unsupported",
                 json.dumps(safe_arguments(arguments)), "pending", timestamp))
            connection.execute("UPDATE tasks SET updated_at = %s WHERE task_id = %s", (timestamp, task_id))
        return action_id

    def finish_action(self, action_id, status, error_category=None):
        if status not in {"succeeded", "failed", "denied", "invalid", "interrupted"}:
            raise ValueError("Unknown action status.")
        timestamp = now()
        with self.database.transaction() as connection:
            cursor = connection.execute("""UPDATE actions SET execution_status = %s,
                error_category = %s, finished_at = %s WHERE action_id = %s""",
                (status, safe_error_category(error_category), timestamp, action_id))
            if cursor.rowcount != 1:
                raise ValueError("Action not found.")
            connection.execute("""UPDATE tasks SET updated_at = %s WHERE task_id =
                (SELECT task_id FROM actions WHERE action_id = %s)""", (timestamp, action_id))

    def finish_task(self, task_id, state):
        timestamp = now()
        result = {"status": state.task_status, "iterations": state.iteration_count,
                  "executed_actions": len(state.action_history)}
        usage = {key: state.token_usage.get(key, 0) for key in
                 ("prompt_tokens", "completion_tokens", "total_tokens")}
        with self.database.transaction() as connection:
            cursor = connection.execute("""UPDATE tasks SET status = %s, updated_at = %s,
                finished_at = %s, api_calls = %s, token_usage = %s, latency_ms = %s,
                final_result = %s WHERE task_id = %s""",
                (state.task_status, timestamp, timestamp, state.api_calls, json.dumps(usage),
                 state.api_latency_ms, json.dumps(result), task_id))
            if cursor.rowcount != 1:
                raise ValueError("Task not found.")

    def get_task(self, task_id):
        with self.database.transaction() as connection:
            return public_row(connection.execute("SELECT * FROM tasks WHERE task_id = %s", (task_id,)).fetchone())

    def list_tasks(self, limit=20, offset=0):
        with self.database.transaction() as connection:
            return [public_row(row) for row in connection.execute(
                "SELECT * FROM tasks ORDER BY started_at DESC, task_id LIMIT %s OFFSET %s", (limit, offset))]

    def get_actions(self, task_id, limit=None, offset=0):
        with self.database.transaction() as connection:
            return [public_row(row) for row in connection.execute("""SELECT * FROM actions
                WHERE task_id = %s ORDER BY created_at, action_order LIMIT %s OFFSET %s""",
                (task_id, limit, offset))]
