"""Compare actual PostgreSQL plans on isolated synthetic rows before/after indexes."""

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from .isolated import isolated_database


def nodes(plan):
    yield plan
    for child in plan.get("Plans", []):
        yield from nodes(child)


def measure(connection, query, parameters):
    row = connection.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query, parameters).fetchone()
    result = row["QUERY PLAN"][0]
    tree = result["Plan"]
    return {
        "execution_ms": result["Execution Time"], "planning_ms": result["Planning Time"],
        "node_types": [node["Node Type"] for node in nodes(tree)],
        "indexes": [node["Index Name"] for node in nodes(tree) if "Index Name" in node],
        "shared_hit_blocks": tree.get("Shared Hit Blocks", 0),
        "shared_read_blocks": tree.get("Shared Read Blocks", 0), "full_plan": result,
    }


def demonstrate(task_count=20_000):
    if not 1000 <= task_count <= 100_000:
        raise ValueError("Use between 1,000 and 100,000 synthetic tasks")
    queries = {
        "task_history_first_page": (
            "SELECT * FROM tasks ORDER BY started_at DESC, task_id LIMIT %s OFFSET %s", (20, 0)),
        "task_history_deep_offset": (
            "SELECT * FROM tasks ORDER BY started_at DESC, task_id LIMIT %s OFFSET %s", (20, task_count // 2)),
        "actions_for_one_task": (
            "SELECT * FROM actions WHERE task_id = %s ORDER BY created_at, action_order LIMIT %s OFFSET %s",
            (f"synthetic-{task_count // 2}", 20, 0)),
        "task_primary_key_lookup": ("SELECT * FROM tasks WHERE task_id = %s", (f"synthetic-{task_count // 2}",)),
    }
    with isolated_database("plan", migrate=False) as database:
        with database.transaction() as connection:
            directory = Path(__file__).resolve().parent.parent / "memory" / "migrations"
            connection.execute((directory / "001_tables.sql").read_text(), prepare=False)
            connection.execute("""INSERT INTO tasks(task_id, goal, status, started_at, updated_at)
                SELECT 'synthetic-' || n, 'Search [REDACTED]', 'completed',
                    '2025-01-01 UTC'::timestamptz + n * interval '1 second',
                    '2025-01-01 UTC'::timestamptz + n * interval '1 second'
                FROM generate_series(1, %s) AS n""", (task_count,))
            connection.execute("""INSERT INTO actions(action_id, task_id, iteration, tool_name,
                    arguments, execution_status, created_at)
                SELECT 'action-' || n || '-' || a, 'synthetic-' || n, a, 'read_page',
                    '{}', 'succeeded', '2025-01-01 UTC'::timestamptz + a * interval '1 second'
                FROM generate_series(1, %s) AS n CROSS JOIN generate_series(1, 5) AS a""", (task_count,))
            connection.execute("ANALYZE tasks")
            connection.execute("ANALYZE actions")
            before = {name: measure(connection, query, params) for name, (query, params) in queries.items()}
            ids_before = {name: [row.get("action_id", row["task_id"]) for row in connection.execute(query, params)]
                          for name, (query, params) in queries.items()}
            connection.execute((directory / "002_history_indexes.sql").read_text(), prepare=False)
            connection.execute("ANALYZE tasks")
            connection.execute("ANALYZE actions")
            after = {name: measure(connection, query, params) for name, (query, params) in queries.items()}
            ids_after = {name: [row.get("action_id", row["task_id"]) for row in connection.execute(query, params)]
                         for name, (query, params) in queries.items()}
            if ids_before != ids_after:
                raise RuntimeError("Index experiment changed query results")
            version = connection.execute("SHOW server_version").fetchone()["server_version"]
        return {"postgresql_version": version, "synthetic_tasks": task_count,
                "synthetic_actions": task_count * 5, "before": before, "after": after,
                "identical_query_results": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=int, default=20_000)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    load_dotenv(".local/database.env", override=False)
    result = demonstrate(args.tasks)
    if args.output:
        args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    # Full plans are available through --output; stdout stays readable.
    summary = {**result, "before": {name: {k: v for k, v in data.items() if k != "full_plan"}
                                    for name, data in result["before"].items()},
               "after": {name: {k: v for k, v in data.items() if k != "full_plan"}
                         for name, data in result["after"].items()}}
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
