# Recruiter demonstration — approximately four minutes

This is a live demonstration of the **local application**, with scripted offline
browser decisions and synthetic source documents. It is not live LLM inference.
The browser, HTTP requests, SSE, citations, metrics and SQLite writes are real.

## Prepare before the timed demonstration

Build the frontend using the [quickstart](../README.md). Use the existing Python
environment/installed Chrome, not a dependency install during the presentation.
Confirm port 8000 is free; do not terminate another application. Open two PowerShell
terminals in `Browsing-AI`. Use a dedicated demo history path so ordinary history is
not mixed with presentation records. Reuse it for the restart; do not delete it.

In terminal A, prepare these trusted settings:

```powershell
$env:AGENT_DB_PATH = (Join-Path (Get-Location) '.local/portfolio-demo/history.sqlite3')
$env:WEBWEAVER_LOGS = '1'
```

No API key, public-source configuration or cloud resource is needed. A Docker-based
alternative is in the [deployment guide](../deployment/README.md), verified only for
the documented Linux/WSL host. Pre-pull/build before the timed demo if using it.

## 0:00–0:30 — startup and scope

```powershell
.\.venv\Scripts\python.exe -m api.web
```

Open http://127.0.0.1:8000/. Show the connected state and “Live LLM disabled” label.
Say: “This is a local research and controlled-browser workspace. Decisions are
scripted offline; I’m demonstrating the integration and its boundaries.”

## 0:30–1:15 — completed task and actual progress

Select **Browser tasks**, enter `local` and click **Queue task**. Watch queued/running,
browser-ready, action and resource-closure events. Inspect the completed status.

Say: “The existing worker launched a real isolated browser, filled and submitted the
bundled fixture, and verified the DOM result. This trail comes from real SSE, not a
timer-generated animation. The offline decision sequence is fixed fill then click.”

If execution is slow, leave the honest loading/error state visible; do not replace it
with a successful screenshot. There is no arbitrary website interaction to demonstrate.

## 1:15–2:00 — evidence and citation

Select **Research workspace**, keep the offline Harbor collection and ask:

> battery backup

Expand the returned power-handbook citation. Show exact quotation, source identifier,
version/chunk, retrieval metadata and the real citation ID. Explain that retrieval and
substring checks are real, but neither proves the answer is semantically complete.
The happy-path prompt is selected for demonstration, not a representative accuracy sample.

## 2:00–2:25 — unanswerable question

Ask:

> lunar launch code

Show the abstention and absence of invented quotations. Say: “The answer is absent
from this approved corpus. That is not a claim about all documents on the internet.”
Point out session-only research, distinct from persistent browser history.

## 2:25–3:00 — observability before restart

In terminal B:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/diagnostics/metrics | ConvertTo-Json -Depth 8
```

Show completed-job outcomes, research-node counts and offline request/token counters.
Explain that two scripted decision requests are not two paid model calls. Tokens
are zero. Terminal A's structured logs join request/job UUIDs without question text,
quotation bodies or raw arguments. Metrics are bounded and process-local.

## 3:00–3:40 — persistent history across restart

Open **Task history** and inspect the completed task's redacted goal/actions. Press
Ctrl+C in terminal A, wait for shutdown, then rerun the same startup command in that
same terminal. Keep `AGENT_DB_PATH` unchanged. Refresh the page and return to history.

The task remains in SQLite. Old ephemeral job cards can report that the job is no
longer retained; they are not resumed. Metrics reset with the process, and research
results disappear on reload. Explain these separate lifecycles rather than implying
that every piece of state is durable.

## 3:40–4:15 — evidence and honest limits

Open the [final report](../diagnostics/milestone-20-report.md) or
[scorecard](evaluation-results.json). Highlight:

- 3/3 authorized completions and 3/3 normal SSE reconnections in the bounded sample.
- Seven quoted answers but only five reference-complete answers on 25 fixed questions.
- The failed initial expiry check and initial regression failure, alongside separate
  rechecks. Do not call the evaluation an unconditional all-green release certificate.
- No live-model accuracy/public deployment/remote CI claim; zero credits this milestone.

Stop the demo normally; keep its history file. No staging, commit, tag or publication
is part of the demonstration.

## Experiment labels to use consistently

| Evidence | Accurate label |
| --- | --- |
| This browser demonstration | Real local browser/HTTP/SSE/SQLite, fixed offline decisions |
| This research demonstration | Synthetic approved corpus, deterministic extraction, no LLM generation |
| Security/controller proposal tests | Scripted adversarial behavior; not live-model jailbreak resistance |
| Historical Milestone 15 | Genuine bounded public HTTPS fetching; extractive answers, known quality failures |
| Historical Milestone 7.1 | One failed provider connection attempt; no successful live response/completion established |
| Milestone 17 model configurations | Genuine generation not run where required; separately capped/authorized experiment exists |
| GitHub CI | Workflow exists and commands ran locally; remote GitHub execution unverified |
