# Milestone 12: optional PostgreSQL and a separate Redis experiment

SQLite remains the default. Its schema, connections and existing data are not
migrated, deleted or copied. PostgreSQL implements the same repository contract
with its own pool/schema. Redis is confined to synthetic learning code: it is not
used by the agent, task memory or job queue. Browser permissions, Groq model,
execution budgets, cancellation and SSE semantics remain unchanged. Nothing
automatically resumes pending/interrupted work.

## Files and dependencies

| New file | Responsibility |
| --- | --- |
| `memory/contract.py` | Seven-method structural `Repository` Protocol |
| `memory/privacy.py` | Existing storage-only redaction shared by both repositories |
| `memory/postgres_database.py` | Configuration, pool, explicit transactions and migration ownership |
| `memory/postgres_repository.py` | Parameterized CRUD and SQLite-compatible public rows |
| `memory/provider.py` | Default SQLite and application-owned optional PostgreSQL lifecycle |
| `memory/migrations/001_tables.sql` | Additive task/action tables and relationships |
| `memory/migrations/002_history_indexes.sql` | Indexes justified by existing history queries |
| `requirements-databases.txt` | Optional Psycopg binary/pool and Redis clients |
| `compose.databases.yml` | Local PostgreSQL/volume and optional Redis service |
| `database_learning/__init__.py` | Package marker; production code never imports this package |
| `database_learning/setup_local.py` | Creates ignored local credentials once without printing them |
| `database_learning/isolated.py` | Owns generated disposable test/experiment schemas |
| `database_learning/query_plans.py` | Synthetic data and actual before/after query plans |
| `database_learning/cache.py` | Synthetic authoritative SQL store, Redis client and cache-aside logic |
| `database_learning/cache_demo.py` | Real hit/miss/TTL/invalidation/unavailability demonstration |
| `database_learning/run_tests.py` | Explicit real-database opt-in for the full test suite |
| `tests/test_repository_contract.py` | Identical repository behavior tests against both databases |
| `tests/test_postgres.py` | Real migrations, rollback, pool, outage and API/job lifecycle checks |
| `tests/test_database_config.py` | Offline configuration/default checks and named lifecycle doubles |
| `tests/test_cache_learning.py` | Real Redis/PostgreSQL checks and separately named cache doubles |
| `memory/ADVANCED_DATABASES.md` | This connection/SQL/transaction/lifecycle guide |
| `diagnostics/milestone-12-report.md` | Actual validation, plans, timings and limitations |

Existing edits extract SQLite's redaction helpers without changing their behavior,
export the Protocol and use it for controller injection, and add provider ownership
to TaskService/app lifespan. README links and `.local/` ignore rules complete the
integration. SQLite SQL and `memory/database.py` are unchanged. No ORM is added.

Optional dependencies are `psycopg[binary,pool]>=3.2,<4` and `redis>=5,<9`. Tested
clients: Psycopg 3.3.11, psycopg-pool 3.3.4 and redis-py 8.2.1. The binary extra
supplies libpq for Windows Python; the pool extra supplies ConnectionPool. Neither
optional driver is required by a SQLite-only installation.

## Setup and shutdown, retaining persistent data

From `Browsing-AI` in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-databases.txt
.\.venv\Scripts\python.exe -m database_learning.setup_local
```

The tested pip 24 Windows install used `--use-feature=truststore` for system
certificate trust; certificate verification was not disabled.

`setup_local.main()` creates `.local/postgres-password.txt`, `.local/redis-password.txt`
and `.local/database.env` only when absent. Passwords are random, LF-terminated and
never printed. Existing files are not overwritten/rotated. Git ignores this entire
directory. Retain credentials with the volume: deleting credential files does not
change passwords already initialized in PostgreSQL.

With local Docker/Compose:

```text
docker compose -f compose.databases.yml up -d --wait
docker compose -f compose.databases.yml --profile cache up -d --wait
docker compose -f compose.databases.yml --profile cache ps
```

The first starts only PostgreSQL; the second additionally starts Redis. Project name
`browsing-ai-databases` isolates these resources from other projects. Bindings are
fixed to **127.0.0.1:55432** (PostgreSQL) and **127.0.0.1:56379** (Redis). Containers
listen on their internal interfaces for Docker forwarding; no database port is
published on all host interfaces. Both use generated secrets. PostgreSQL uses named
volume `pg_data`. Optional Redis uses the `cache` profile, requires authentication,
disables persistence and caps memory at 64 MiB with `allkeys-lru`.

This machine has Docker inside WSL `Ubuntu-Recovery`, not Windows PATH. In a WSL
terminal, keep the distribution active while Windows Python uses localhost:

```text
cd "/mnt/d/Data Sciece Mastery/WebWeaver/Browsing-AI"
docker compose -f compose.databases.yml --profile cache up
```

Attached Compose avoids this distribution's idle shutdown stopping containers.
No WSL/host networking configuration or existing services need to be changed.
For routine shutdown/cleanup, retain the named volume:

```text
docker compose -f compose.databases.yml --profile cache stop
docker compose -f compose.databases.yml --profile cache down
```

The first stops services; the second also removes their containers/network. Do not
add a volume-removal flag for routine cleanup. Experiment contexts delete only
their own generated schemas/exact cache keys, never application schemas or volumes.

## Environment configuration

| Setting | Default / meaning |
| --- | --- |
| `BROWSING_AI_DB_BACKEND` | `sqlite`; explicitly select `postgresql` for the API |
| `AGENT_DB_PATH` | Existing SQLite file behavior, unchanged |
| `BROWSING_AI_POSTGRES_DSN` | Required for PostgreSQL; use the ignored generated file |
| `BROWSING_AI_POSTGRES_SCHEMA` | `browsing_ai`; dedicated lowercase identifier, max 63 ASCII characters |
| `BROWSING_AI_PG_POOL_MIN` / `BROWSING_AI_PG_POOL_MAX` | 1 / 3 connections; validated within 1–10 |
| `BROWSING_AI_PG_ACQUIRE_TIMEOUT` | 2 seconds; range 0.05–30 |
| `BROWSING_AI_PG_STARTUP_TIMEOUT` | 5 seconds; range 0.05–30 |
| `BROWSING_AI_REDIS_URL` | Learning scripts only; generated authenticated loopback URL |

Python configuration also exposes connect_timeout (default 2, range 1–10 seconds)
and max_waiting (default 8, range 1–100). DSNs require an explicit loopback host;
remote hostaddr/service indirection is rejected. Reserved/public schemas and SQL
punctuation are rejected. Configuration repr and errors omit DSNs/passwords.
Explicit SQLite `database_path` takes precedence over backend environment settings.

Launch the local API with PostgreSQL without printing credentials:

```powershell
.\.venv\Scripts\python.exe -c "from dotenv import load_dotenv; load_dotenv('.local/database.env'); import os; os.environ['BROWSING_AI_DB_BACKEND']='postgresql'; from api.__main__ import main; main()"
```

This retains the API's offline model default. Standalone callers can use
`with PostgresDatabase(PostgresConfig.from_environment()) as database`, construct
`PostgresRepository(database)` and inject it into AgentController. The controller's
historical no-injection fallback stays SQLite; it never creates an unowned global
pool. Never print DSNs or commit locally generated environment/secret files.

## Contract, redaction and schema

The runtime-checkable `Repository` Protocol defines create_task, begin_action,
finish_action, finish_task, get_task, list_tasks and get_actions. Neither database
needs inheritance or a SQL translator. Resource ownership stays outside the CRUD
contract. Both implementations run the same behavioral contract tests.

`safe_goal` retains a known operation plus a redacted label. `safe_arguments` keeps
only existing public fixture selectors, redacts text/URLs/other values and avoids
arbitrary argument names. `safe_error_category` retains fixed codes or `other_error`.
These are the existing storage rules, not new browser permissions. SQLite module
helper imports remain available for compatibility.

PG mirrors public task/action fields, primary keys, NOT NULL requirements and the
action-to-task foreign key with no cascading parent deletion. IDs remain TEXT,
so unknown/injection-like strings return missing results rather than UUID cast
errors. JSON metadata stays TEXT JSON. Native TIMESTAMPTZ values are converted to
ISO strings by `public_row`, which also removes the internal `action_order` identity
column. This sequence replaces SQLite rowid as the stable action tie-breaker.
Native differences such as PG primary-key non-null semantics/timestamp/sequence
types are internal; the repository contract matches. Raw administrative SQL can
bypass application redaction in either database.

## Migrations, SQL and indexes

`initialize()` leases a connection and takes a transaction-scoped advisory lock
with a fixed application key plus schema hash. It creates the dedicated schema
and memory_schema_versions table if absent, reads versions, and rejects unknown
future/noncontiguous versions. Missing trusted SQL files execute in order with
bound version INSERTs. DDL/index/version records commit together or roll back
together. The lock serializes concurrent cold initialization. Production migrations
contain no DROP, TRUNCATE, data copy or table rebuild.

| Method | SQL and transaction boundary |
| --- | --- |
| create_task | One INSERT with generated UUID, redacted goal, running status and timestamps |
| begin_action | INSERT pending redacted action and UPDATE parent timestamp atomically |
| finish_action | UPDATE outcome/error/time, check row count, UPDATE parent via action-ID subquery atomically |
| finish_task | One UPDATE of final status/times/counters/structured summary, never observations or model prose |
| get_task | SELECT by primary key; missing row becomes None |
| list_tasks | SELECT ORDER BY started_at DESC, task_id ASC with LIMIT/OFFSET |
| get_actions | SELECT WHERE task_id ORDER BY created_at, action_order with LIMIT/OFFSET; NULL limit means all |
| transaction | SET LOCAL search_path to a quoted schema and pg_catalog inside an explicit transaction |
| initialize | Advisory lock, CREATE IF NOT EXISTS, version SELECT, trusted migration scripts, bound version INSERTs |
| Pool check | SELECT 1 before handing a borrowed connection to a caller |

Values use `%s` parameters; SQLite retains `?`. Schema identifiers use
`psycopg.sql.Identifier`. Migration files contain only trusted static SQL. Missing
finish IDs raise ValueError after rollback, matching existing SQLite behavior.

`tasks_history(started_at DESC, task_id ASC)` matches task history ordering and
pagination. `actions_history(task_id, created_at, action_order)` matches the parent
filter/order and supports foreign-key referencing-row lookup through its leading
column. Primary keys already have indexes. No redundant single-column action index
or speculative goal/JSON index is added. The planner can still choose bitmap scan
plus a small Sort; the actual demonstration records that decision.

## Connections, leases and lifecycle

PostgresConfig validates/reads settings. `_SafeConnection.connect` replaces raw
connect exceptions before pool background retry logging can print them. The pool
uses dict_row, autocommit=True, open=False, one maintenance worker, bounded size/
waiters/acquisition and a connect timeout. Session options set UTC, statement_timeout
5 seconds, lock_timeout 2 seconds and idle_in_transaction_session_timeout 10 seconds.
These database bounds do not alter existing agent/browser/model budgets.

`open()` holds a lifecycle lock, explicitly starts the pool and waits for minimum
connections. Known failure closes resources and raises sanitized MemoryDatabaseError;
unexpected exceptions/interrupts also close before propagating. An already stopped
pool is not silently restarted. `close()` idempotently closes connections/workers.
Database __enter__/__exit__ provide explicit standalone ownership.

`transaction()` borrows with pool.connection(timeout=...), enters an explicit
connection.transaction(), sets a transaction-local search path and yields. Success
commits; any exception rolls back; leaving the borrow returns the connection.
Pool exhaustion/closed/error states and SQL errors become MemoryDatabaseError.
The pool discards broken connections. No repository operation retries database
writes or external browser effects. See [Psycopg pool lifecycle](https://www.psycopg.org/psycopg3/docs/advanced/pool.html).

RepositoryProvider.open owns optional pool/migrations; get returns normal SQLite
repositories or one ready stateless PG repository; close releases its pool.
Unstarted PostgreSQL access fails safely. API lifespan opens storage before its
job worker and joins the worker before pool close, including failure paths. Nested
test lifespans close only resources they opened. Asyncio helpers perform startup/
join waits, never browser execution. Each request/job owns a short connection lease.
Psycopg connections may be leased by different threads sequentially; unlike
Playwright they are not bound to the creating thread. No SQL transaction or lease
spans browser/model work, TTL waits or SSE streams.

## Query-plan experiment

```powershell
.\.venv\Scripts\python.exe -m database_learning.query_plans --output .local/query-plans.json
```

`isolated_database` creates a generated bai_plan_<uuid> schema/pool. The demo uses
migrate=False, loads exact table migration 001, generates 20,000 synthetic tasks
and five actions/task with parameterized generate_series, and ANALYZEs tables.
It runs exact history/PK query shapes with EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON),
adds exact index migration 002, ANALYZEs and measures identical queries/inputs again.
Returned result IDs are compared. No production index is dropped/disabled.

`measure` records actual Execution Time, Planning Time, plan nodes/index names and
root buffer counters. `nodes` is a recursive generator walking child Plans.
`demonstrate` owns generation/comparison; `main` validates 1,000–100,000 task counts,
loads local settings and optionally saves full plans. EXPLAIN is prefixed only to
internal static SELECTs, never client-provided SQL. Cleanup drops only the generated
schema and closes its pool. The ignored plan artifact remains available for review.

Measurements are server execution times, not planner cost units/HTTP latencies or
a statistical benchmark. Before runs first; cache warmth, index construction,
sampled statistics and instrumentation affect times. The PK control uses the same
index before/after, so its timing difference cannot be attributed to new indexes.
Deep OFFSET still visits skipped entries. See [PostgreSQL EXPLAIN](https://www.postgresql.org/docs/16/using-explain.html)
and the validation report for actual values/plans.

## Separate cache-aside lifecycle

```powershell
.\.venv\Scripts\python.exe -m database_learning.cache_demo
```

SyntheticMetadata is frozen/extra-forbid and contains only UUID task_id, one known
status and nonnegative integer revision. SyntheticTaskStore accepts only generated
bai_cache_/test schemas. It CREATEs synthetic_cache_tasks with PK, status CHECK
and revision CHECK. create INSERTs a generated queued row; get SELECTs one bound
ID/validates it; update validates status and uses UPDATE revision=revision+1
RETURNING. Each query has its own short PostgreSQL transaction. No real task goals,
arguments or observations are read by this experiment.

local_redis validates loopback URL/scheme and rejects query/fragment overrides. Its
pool permits at most 3 connections with 0.2-second connect/socket timeouts and zero
automatic retries. finally closes the client and disconnects its pool, including
constructor/body failures. The [redis-py guide](https://redis.io/docs/latest/develop/clients/redis-py/)
describes the underlying client operations.

TaskMetadataCache validates a 1–60 second TTL and makes a unique experiment prefix.
key normalizes UUIDs. get performs GET and strict validation: matching cached
metadata returns hit without SQL. Missing/malformed/mismatched data reads PostgreSQL
as miss; Redis errors read it as unavailable; no client means disabled. PostgreSQL
errors propagate. Existing authoritative rows are written with SETEX; a Redis write
error preserves the SQL result and reports unavailable. CacheRead carries item/source.
There is no negative caching. invalidate DELs only that exact key and reports command
success; there is no FLUSHDB/FLUSHALL. Commit the SQL update before invalidating.
Failed invalidation or concurrent fill can leave stale values until TTL: this is
not strong cache coherence or an atomic DB/cache transaction.

cache_demo.demonstrate observes miss/hit, actual PTTL/EXISTS expiry, another miss,
SQL update, DEL invalidation, refreshed revision, and real TCP connection refusal
on a reserved unused loopback port while PostgreSQL remains authoritative. It does
not stop Redis or claim running-server failover testing. wait_for_expiry uses bounded
short waits and perf_counter to report actual expiry wait. main owns isolated schema,
Redis client/pool and final exact-key/schema cleanup. All metadata is synthetic.

## Tests and cleanup safety

Standard discovery makes no optional database connections:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

With local servers running, explicitly opt in to all real integrations:

```powershell
.\.venv\Scripts\python.exe -m database_learning.run_tests
```

The runner loads ignored local settings, sets BROWSING_AI_RUN_DB_INTEGRATION=1 and
runs the complete suite. Missing packages/configuration/servers fail rather than
silently skip. Standard discovery explicitly skips the 23 real-database cases.
Optional driver-only tests also skip if their extras are absent. The report separates
real integrations, controlled doubles and skips.

Shared tests cover reopen/persistence, stable ties/pagination, redaction, injection-like
IDs, foreign keys, ordinary rollback and atomic parent/action writes. Failure triggers
exist only in temporary SQLite/generated PG schemas. PG tests verify versions,
concurrent migration locking, distinct backend PIDs for concurrent leases, pool
exhaustion/recovery, unavailable endpoints, startup cleanup and API/job execution.
A real offline browser job persists to PG while an existing SQLite file stays
byte-identical. Redis tests use real GET/SETEX/DEL/TTL with real PostgreSQL and real
connection refusal. Named MockedCacheTests and two lifecycle-double tests are
separate evidence; they do not establish real server behavior.

isolated_database accepts only test/plan/cache purposes, generates its name itself,
and drops only that exact owned namespace with Identifier-quoted DROP SCHEMA CASCADE
in finally. An enclosing finally closes the pool even if schema cleanup fails.
An outage may leave a disposable schema; cleanup never broadens its target or removes
application data/volumes. Pool close cannot force a borrower to finish, so callers
must stop users first, as app lifespan does.

## Remaining limitations

Local development only: generated secrets are not a production secret manager.
TLS/backups/HA, separate least-privilege migration roles, online large-table index
builds, data transfer from SQLite and distributed/durable job scheduling are absent.
Transactional CREATE migrations can take locks on existing PG tables. Offset pages
can shift during writes and deep offsets stay costly. Existing uncertain-outcome
semantics after browser effects/final write failure remain; no work is retried/resumed.
Docker major tags can advance patch versions; actual tested versions are recorded.
Query timing is workload-specific. Synthetic cache-aside can be stale until TTL/
invalidation and has no stampede protection. PostgreSQL selection is explicit and
Redis remains entirely outside production task memory/queues. No live LLM calls
are part of setup, tests or demonstrations.
