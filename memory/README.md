# Milestone 08: SQLite agent history

Milestone 12 preserves this SQLite behavior and adds an optional PostgreSQL
repository. See [advanced database engineering](ADVANCED_DATABASES.md) for the
shared contract, pooled connections, additive migrations and separate Redis experiment.

Persistence is enabled by default in `AgentController.run()`. It records history;
it does not supply past tasks to the model, change decisions, or resume actions.
No dependency was added: SQLite ships with Python.

## Files

- `memory/__init__.py` exports `Database`, `MemoryDatabaseError`, and
  `MemoryRepository` for callers.
- `memory/database.py` owns the file location, schema creation, connection lifetime,
  foreign-key setting, transactions, and safe database exceptions.
- `memory/repository.py` owns parameterized SQL, IDs, UTC timestamps, retrieval,
  and conservative storage redaction. It does not import the agent or browser.
- `memory_demo.py` is an offline command-line example. `record` uses mocked model
  responses against the real local fixture; `history` only reads SQLite.
- `tests/test_memory.py` has 16 tests using temporary database files, including
  two separate Python subprocesses. It never constructs a live API client.
- `diagnostics/milestone-08-offline-tests.txt` records the complete final test run.
  `diagnostics/milestone-08-persistence-demo.txt` records the separate-process demo.

Existing file changes: the controller wraps its unchanged decision loop and tool
execution in persistence calls; `AgentState.task_id` identifies the stored task;
the existing agent test classes now select temporary files through `AGENT_DB_PATH`;
`.gitignore` excludes SQLite files and sidecars. Earlier Milestone 07 changes in
the working tree were retained.

## Configuration and retrieval

The default file is `agent.db` at the project root. Select another local file with
`AGENT_DB_PATH` or explicitly construct a repository. An explicit `Database(path)`
takes precedence over the environment. Relative paths resolve from the current
working directory; missing parent directories are created. Use file databases,
not SQLite's special `:memory:` name, because connections are short-lived.

```python
from memory import Database, MemoryRepository
from agent import AgentController

repository = MemoryRepository(Database("data/agent.db"))
controller = AgentController(client, dispatcher, memory_repository=repository)
state = controller.run("Search for a query")
task = repository.get_task(state.task_id)
previous_tasks = repository.list_tasks(limit=20)
actions = repository.get_actions(state.task_id)
```

Returned rows are ordinary dictionaries. JSON columns remain JSON strings; use
`json.loads(row["arguments"])`, for example. A missing task returns `None`; a
missing task's history returns `[]`. Lists use timestamp order with a tie-breaker.
There is no long-lived connection to close on the repository: every operation
closes its own connection before returning, including reads and failures.

## Schema

`tasks` has one row per call to `run()`:

| Column | Meaning |
| --- | --- |
| `task_id TEXT PRIMARY KEY` | New UUID, independent of model IDs |
| `goal TEXT` | Sanitized goal label, such as `Search [REDACTED]` |
| `status TEXT` | Initially `running`; final controller status on normal exit, `failed` on caught interruption/error |
| `started_at`, `updated_at TEXT` | UTC ISO timestamps |
| `finished_at TEXT` | NULL until finalized |
| `api_calls INTEGER` | Actual model-client attempt count, including failed attempts |
| `token_usage TEXT` | JSON with prompt, completion and total token counts |
| `latency_ms REAL` | Controller's existing accumulated API latency |
| `final_result TEXT` | JSON summary of status, iterations and executed-action count |

`actions` stores every **model-requested tool attempt**, including invalid or denied
calls. Automatic observation reads are not model decisions and are not separate
action rows.

| Column | Meaning |
| --- | --- |
| `action_id TEXT PRIMARY KEY` | New UUID for each attempt, even if model IDs repeat |
| `task_id TEXT NOT NULL REFERENCES tasks(task_id)` | Required parent task; no orphan actions |
| `iteration INTEGER` | Controller iteration when the call was requested |
| `tool_name TEXT` | Known browser tool name or `unsupported` |
| `arguments TEXT` | Sanitized argument JSON |
| `execution_status TEXT` | `pending`, then `succeeded`, `failed`, `denied`, `invalid`, or `interrupted` |
| `error_category TEXT` | Known error category, generic `other_error`, or NULL |
| `created_at`, `finished_at TEXT` | Attempt start and outcome timestamps |

An index on `actions(task_id)` supports history lookup. Default foreign-key delete
behavior prevents deleting a task that still has actions. No history is deleted
automatically.

## SQL and transaction boundaries

All user/data values are bound with SQLite `?` parameters, including retrieval IDs
and list limits. Values are never concatenated into SQL. Table creation, index
creation, and PRAGMA statements are fixed SQL with no user input.

`Database.transaction()` opens a connection, sets `PRAGMA foreign_keys = ON`
**on that connection**, issues `BEGIN`, and yields it. Success commits; any exception
rolls back; `finally` closes it. A SQLite or filesystem failure becomes a generic
`MemoryDatabaseError` without raw exception text or potentially sensitive data.
Unexpected programming exceptions still propagate after rollback and closure.

Repository queries and their atomic boundaries:

1. Initialization executes `CREATE TABLE IF NOT EXISTS` for both tables and
   `CREATE INDEX IF NOT EXISTS` in one transaction. It does not use `executescript`,
   which could introduce implicit transaction behavior.
2. `create_task()` uses one parameterized `INSERT INTO tasks ... VALUES (?, ...)`
   transaction to save the initial running task before any observation or API call.
3. `begin_action()` inserts a `pending` action and updates its parent task's
   `updated_at` **together**. Failure of either write rolls back both. A regression
   test makes the second write fail with a trigger and checks that no action remains.
4. `finish_action()` updates status, category and finish timestamp, then updates
   the parent timestamp using a subquery on the action ID, in one transaction.
5. `finish_task()` atomically updates final status, timestamps, counters, latency,
   and sanitized summary with a single `UPDATE`. Unknown IDs are explicit errors.
6. `get_task()` uses `SELECT ... WHERE task_id = ?`; `get_actions()` uses
   `SELECT ... WHERE task_id = ? ORDER BY created_at, rowid`; `list_tasks()` orders
   newest first and binds its limit. Reads also use the connection context.

No database transaction spans a browser operation or network call. SQLite cannot
atomically commit an external browser side effect. The two-phase `pending`/outcome
record makes this uncertainty visible rather than claiming exactly-once execution.

## Agent execution flow and failures

1. `run()` creates the repository if none was injected, persists a new task, and
   assigns `state.task_id`.
2. The existing observation, model, validation, allowlist, and completion logic runs
   with its original budgets. Memory never grants selectors or changes tool calls.
3. Before each requested tool, the controller reuses `_sanitize_log_arguments()`
   and commits an attempt. A failed attempt write prevents browser execution.
4. The original tool method runs unchanged. Its new errors and outcome determine
   the stored execution status. Denials and malformed calls are recorded too.
5. Every ordinary exit, including budget exhaustion and zero deadline, finalizes
   the task with its counters and result summary. An unexpected exception or caught
   interrupt marks the task failed, attempts to mark the action interrupted, and
   re-raises the original exception. No exception text is stored.
6. Database failures propagate explicitly. If a secondary finalization write fails
   while handling another exception, the controller logs a generic message and
   preserves the original exception. It never retries a browser action to repair
   an uncertain database outcome.

A hard process kill can leave a `running` task or `pending` action, and a failed
outcome write may leave an already-executed action marked `pending`. Such rows are
historical evidence with an unknown outcome; reopening the database does not alter
them or execute anything. There is no automatic recovery/resume function.

## Privacy choices

Existing diagnostic redaction is the first filter for action arguments. The
repository then applies an independent conservative filter even for direct API
callers: only the four public fixture selector strings are retained; text, URLs,
other selectors, unknown field names and values are redacted. This storage-only
list has no role in authorizing browser actions. Custom authorized selectors may
execute normally but are redacted from memory until a deliberate storage-policy
change is made.

Arbitrary prose cannot reliably be classified as non-sensitive. Goals therefore
retain only a recognized operation word; the remainder is redacted. Final results
are structured summaries, not copied webpage text. Cookies, raw observations,
conversation messages, exception details, form values, API credentials, and model
prose are never submitted to SQLite. Error categories and tool names are restricted
to known labels. This intentionally trades verbatim history for safe metadata.
The live in-memory goal and completion check still use the original goal.

## Reproduce across two executions

From the project directory in PowerShell:

```powershell
.\.venv\Scripts\python.exe memory_demo.py record --db data\agent.db
.\.venv\Scripts\python.exe memory_demo.py history --db data\agent.db
```

The first process creates a task with one mocked denial, a successful fill, and a
successful click. It independently checks the real fixture's result text. The
second process retrieves the same task ID and all three records without launching
a browser or model. The successful sequence is demonstration data only, not agent
decision logic. `api_calls` in this example counts mocked calls; live credits used: 0.

## Actual validation, 2026-12-27

The original 46 tests passed after persistence integration. Sixteen new tests were
then added. The final full command was:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Result: **62 tests in 18.736 seconds, OK**. All databases used during testing and
the recorded two-process demo were temporary. `git diff --check` passed, and
`git check-ignore` confirmed database and journal patterns. No live API calls were
made. The two-process recording independently verified the local result and then
retrieved the same completed task, with action statuses `denied`, `succeeded`,
`succeeded`, from a second Python process.
