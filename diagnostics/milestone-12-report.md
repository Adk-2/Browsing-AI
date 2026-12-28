# Milestone 12 validation — 2026-12-28

Implemented an optional pooled PostgreSQL repository and a separate synthetic
Redis cache-aside experiment. SQLite remains the default; its data/schema are
not migrated, copied, deleted or overwritten. See
[the complete database guide](../memory/ADVANCED_DATABASES.md) for every new file,
connection, query, transaction, index, pool operation and cache lifecycle.

## Baseline inspection and scope

The application repository began clean at `afa8891` (`Milestone 11: finalize
background jobs, streaming tests, and docs`). Inspected SQLite schema, repository
methods/redaction, controller injection, API/storage/job lifespan, dependencies,
tests, Git and local runtime tooling before implementation. No staging, commits,
resets or modification of existing credential files were performed by this work.

Baseline command:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Actual result before changes: **133 tests in 94.004 seconds — OK**.

The model (`openai/gpt-oss-20b`), browser allowlists, execution budgets, async reader,
job semantics and SSE behavior were preserved. The controller change is its
repository type annotation. No live Groq request was made.

## Architecture and data preservation

- A seven-method structural Repository Protocol expresses the existing interface.
  SQLite keeps its implementation/SQL/connection behavior; redaction helpers were
  extracted without changing rules. PostgreSQL shares those helpers and returns
  the same dictionary/JSON-string/ISO-timestamp contract.
- PostgreSQL uses Psycopg 3 and a small explicit pool (default min 1/max 3, eight
  waiters, two-second acquisition and five-second startup limits). Each method
  borrows one exclusive lease and finishes its transaction before returning.
  Connection errors and pool retry logs are sanitized.
- API lifespan opens storage/migrations before its existing worker; shutdown joins
  the worker before closing pool resources. SQLite explicit-path behavior wins
  over optional backend environment configuration. Default SQLite imports do not
  require optional database drivers.
- Two additive PostgreSQL migrations create task/action tables and history
  indexes. Transaction-scoped advisory locking serializes schema initialization;
  version records/DDL commit atomically. Unsupported future versions fail without
  deleting data. There is no production DROP, rebuild, data transfer or resumption.
- Task history uses `(started_at DESC, task_id ASC)`. Action history uses
  `(task_id, created_at, action_order)`; the identity ordinal replaces SQLite rowid
  for deterministic ties. Primary/foreign keys preserve parent/action relationships.
- A separate learning package reads only generated synthetic metadata. Redis is
  not imported/integrated by production API, queue or agent persistence code.
  Cache misses/errors read PostgreSQL; writes use TTL, updates explicitly invalidate.

The PostgreSQL API/background-job integration test executed a real offline Chrome
fill/click, persisted completed task/action metadata, shut down the worker/pool,
and verified a separate pre-existing temporary SQLite file stayed byte-for-byte
unchanged. Pending/running historical rows remain history, not resumption commands.

## Local environment actually used

Docker was available inside WSL `Ubuntu-Recovery` (Ubuntu 26.04.1), not on Windows
PATH. Docker Engine 29.10.2 and Compose v5.8.1 ran a separate project named
`browsing-ai-databases`. Existing unrelated containers and volumes were untouched.

Actual servers: **PostgreSQL 16.16** (`postgres:16-alpine`) and **Redis 8.12.2**
(`redis:8-alpine`). Actual Windows clients: **Psycopg 3.3.11**, **psycopg-pool 3.3.4**,
**redis-py 8.2.1**. Optional dependencies were installed in the project's existing
virtual environment; base requirements were unchanged. Pip used Windows trusted
certificates, retaining certificate verification.

Verified actual published listeners:

```text
browsing-ai-databases-postgres-1 127.0.0.1:55432->5432/tcp
browsing-ai-databases-redis-1    127.0.0.1:56379->6379/tcp
```

Generated local passwords/environment files are inside ignored `.local/`, not
source. PostgreSQL has a named persistent volume. Redis is an optional Compose
profile, authenticated, nonpersistent and memory-capped. No public database
binding or paid cloud service was used. WSL idle shutdown initially stopped the
containers; an attached validation session kept them available without changing
host/WSL networking or system service configuration.

## Actual test results: executed, skipped and mocked

Final real-local-database opt-in command:

```powershell
.\.venv\Scripts\python.exe -m database_learning.run_tests
```

**177 tests in 88.480 seconds — OK**, exit code 0. **177 executed/passed; 0 skipped;
0 failures/errors.** This includes all 133 baseline tests and 44 added tests.

Standard offline discovery was then run independently without opt-in:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

**177 collected in 102.010 seconds — OK (skipped=23)**: **154 executed/passed** and
**23 explicitly skipped real-database cases**, with no failures/errors. Optional
packages were installed for this run; absent extras would also explicitly skip
their driver-only checks. Standard discovery did not open PostgreSQL/Redis.

Added test evidence:

| Category | Count | What actually ran |
| --- | ---: | --- |
| Shared SQLite contract | 9 | Real temporary SQLite: persistence/reopen, stable pagination/ties, redaction, bound values, FK and rollback |
| Shared PostgreSQL contract | 9 | The same checks against real local PostgreSQL, not a mock |
| PostgreSQL integration | 9 | Real migrations/locking, pool exhaustion/recovery, SQL rollback, separate backend PIDs, unavailable endpoint/startup, offline browser job and lifecycle cleanup |
| Redis integration | 5 | Actual Redis GET/SETEX/DEL/TTL with authoritative PostgreSQL, malformed payload recovery and a real unavailable cache endpoint |
| Configuration/provider checks | 7 | Five local configuration/default checks; two explicitly mocked provider/pool lifecycle-failure checks |
| Named MockedCacheTests | 5 | Controlled store/Redis doubles for disabled/write-failure/DB-failure/configuration/cleanup paths |

Thus **23 new real PostgreSQL/Redis integration tests executed successfully** in
the opted-in run. **Seven new controlled-double tests** are distinct from server
evidence; the remaining 14 new checks use actual SQLite or local configuration.
Existing baseline model doubles remain offline as before.

Specific evidence includes: an orphan insert and parent deletion fail under the
real foreign key; a trigger makes the second write of begin_action fail and the
earlier INSERT rolls back; an SQL error does not poison the next pool borrower;
two concurrent leases report different pg_backend_pid values; a held size-one pool
times out its second acquisition and serves requests after return; concurrent
migrations leave exactly versions 1/2; failed startup closes the pool before any job
worker begins. Unavailable database/cache tests use reserved unused loopback ports
and real TCP refusal, not stopping shared running services or mocking network errors.

One expected sanitized pool warning appeared in the failed-startup test. The
pre-existing Starlette/HTTPX TestClient deprecation warning remains visible. Neither
was suppressed or treated as a test failure. `pip check` reported **No broken
requirements found**, and whitespace checks passed with Windows LF/CRLF notices.

## Actual EXPLAIN ANALYZE measurements

Command:

```powershell
.\.venv\Scripts\python.exe -m database_learning.query_plans --output .local/query-plans.json
```

Actual generated data: **20,000 tasks and 100,000 actions** in an isolated schema.
Before measurement used table/PK migration 001 only; after measurement added exact
history-index migration 002. Both used identical SELECTs/parameters, ANALYZE,
EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON), and verified identical query result IDs.
No production index was dropped/disabled. Full raw JSON plans remain in ignored
`.local/query-plans.json` for review; the synthetic schema was removed afterward.

| Query | Before execution ms | After execution ms | Before planning ms | After planning ms |
| --- | ---: | ---: | ---: | ---: |
| Task history, first 20 rows | 2.723 | 0.033 | 0.417 | 0.223 |
| Task history, offset 10,000 | 4.043 | 1.112 | 0.030 | 0.037 |
| Actions for one task | 4.713 | 0.215 | 0.211 | 0.461 |
| Task primary-key lookup | 0.109 | 0.046 | 0.041 | 0.040 |

| Query | Actual before plan | Actual after plan |
| --- | --- | --- |
| First/deep task history | Limit → Sort → Seq Scan | Limit → Index Scan using tasks_history |
| Actions for one task | Limit → Sort → Seq Scan | Limit → Sort → Bitmap Heap Scan → Bitmap Index Scan using actions_history |
| Primary-key control | Index Scan using tasks_pkey | Index Scan using tasks_pkey |

Root buffer counters (shared hits/reads): first task page **286/0 → 1/2**; deep
offset **286/0 → 146/49**; action history **1424/0 → 5/3**. The indexed deep-offset
scan still visited **10,020 rows** to return 20. The action plan retained a small
Sort; the report does not claim indexes remove every sort. The primary-key control
used the same existing index, so its timing difference is not a new-index benefit.

These are measured PostgreSQL server times, not theoretical speedups or planner
cost units. Before always ran first; data/cache warmth, index construction, sampled
statistics, instrumentation and machine load affect these single-run values.
Buffer reads can also be served by OS cache. No production throughput/latency
guarantee or statistical benchmark conclusion is claimed.

## Actual Redis lifecycle experiment

Command:

```powershell
.\.venv\Scripts\python.exe -m database_learning.cache_demo
```

Final recorded real Redis 8.12.2/PostgreSQL run:

| Step | Actual outcome |
| --- | --- |
| First read | miss; PostgreSQL read and Redis SETEX |
| Second read | hit; no extra PostgreSQL read |
| TTL before wait | 998 ms remaining |
| Observed expiry wait | 0.9999816 seconds |
| Read after TTL expiry | miss; authoritative PostgreSQL read |
| Commit update, invalidate | completed revision 1; DEL succeeded |
| Read after invalidation | miss; returned revision 1 |
| Redis endpoint unavailable | unavailable; PostgreSQL result returned |
| Authoritative SELECT count | 4 |
| Fallback matched updated PostgreSQL row | true |

The cache stored only generated UUID/status/revision metadata. No real task goal,
argument, credential, page text or model output was cached. The experiment deleted
only its exact key and generated schema, never FLUSHDB/FLUSHALL. TTL and invalidation
were observed on the real server; failure branches using doubles are listed
separately above. Cache outage testing was real connection refusal on a different
unused port, not an HA/failover test of the running Redis server.

## Cleanup, preserved resources and limitations

Verified zero remaining owned synthetic test/plan/cache/probe schemas after cleanup.
Stopped only this project's PostgreSQL/Redis containers; both exited normally.
Verified the named **browsing-ai-databases_pg_data volume remains**. Credential files
and the full-plan artifact remain ignored locally. No persistent volume or SQLite
data was removed. Compose config validation passed, Git ignores secret/output
files, and no generated logs/profiles/databases/credentials were staged or committed.

**Live LLM API calls: 0. Cloud database expenses: 0.**

Remaining limits: local development rather than production HA/security operations;
no SQLite data-transfer tool, TLS/backups/replication, separate migration role or
online/concurrent large-index migration policy. Current transactional CREATE scripts
can take locks on existing PostgreSQL tables. A pool is per application/process,
and owners must stop borrowers before close. Existing job restart/uncertain-browser-
outcome semantics remain; nothing resumes/retries work. Deep offsets remain costly
and pages can shift during new writes. Docker major tags can advance patch versions;
tested versions are recorded here. Synthetic cache-aside has possible stale entries
until TTL/invalidation and no stampede/atomic DB-cache coherence mechanism. Redis
remains optional and outside production task memory/queues. Query measurements
are workload-specific, not general performance promises.
