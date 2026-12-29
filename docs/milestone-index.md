# Evidence and implementation index

Historical reports describe their own code state and environment, not additional
claims about the current supported application. Start with the [root README](../README.md),
[architecture](architecture.md), [case study](engineering-case-study.md) and
[final report](../diagnostics/milestone-20-report.md).

| Milestone / area | Existing implementation guide | Historical measured evidence |
| --- | --- | --- |
| Browser/tool/controller investigation | [Engine](../browser/engine.py), [controller](../agent/controller.py) | [7.1 investigation, failed live connection and mocked recovery](../diagnostics/milestone-07.1-report.md) |
| SQLite persistence | [Memory](../memory/README.md) | [Offline tests](../diagnostics/milestone-08-offline-tests.txt), [persistence demo](../diagnostics/milestone-08-persistence-demo.txt) |
| Async batch reading | [Async guide](../browser/ASYNC_READER.md) | [9 report](../diagnostics/milestone-09-report.md) |
| Local HTTP API | [API guide](../api/README.md) | [10 report](../diagnostics/milestone-10-report.md) |
| Jobs / SSE | [Jobs guide](../api/JOBS.md) | [11 report](../diagnostics/milestone-11-report.md) |
| PostgreSQL / Redis experiments | [Database guide](../memory/ADVANCED_DATABASES.md) | [12 plans/cache/results](../diagnostics/milestone-12-report.md) |
| Retrieval / citations | [Knowledge guide](../knowledge/README.md) | [13 report](../diagnostics/milestone-13-report.md) |
| RAG failure diagnostics | [Failure-analysis guide](../knowledge/FAILURE_ANALYSIS.md) | [13.1 oracle/ablation/held-out report](../diagnostics/milestone-13.1-report.md) |
| Bounded research graph | [Workflow guide](../research_workflow/README.md) | [14 report](../diagnostics/milestone-14-report.md) |
| Authorized public HTTPS | [Public reader guide](../public_research/README.md) | [15 genuine HTTP transport / answer failures](../diagnostics/milestone-15-report.md) |
| Scripted security evaluation | [Threat model](../security_evaluation/README.md) | [16 report and known gaps](../diagnostics/milestone-16-report.md) |
| Answer quality | [Quality guide](../answer_quality/README.md) | [17 report: no genuine generation result](../diagnostics/milestone-17-report.md) |
| Frontend / backend integration | [Frontend guide](../frontend/README.md) | [18 report/screenshots](../diagnostics/milestone-18-report.md) |
| Containers / CI / observability | [Deployment guide](../deployment/README.md) | [19 report](../diagnostics/milestone-19-report.md) |
| Final portfolio / release preparation | [Demo](demo-guide.md), [checklist](release-checklist.md) | [20 report](../diagnostics/milestone-20-report.md), [scorecard](evaluation-results.json) |

Experimental selectors, relaxed gates, oracle answers and public-reader results must
retain their labels. A historical live HTTPS fetch is not a live-model generation
measurement; a mocked recovery is not a successful provider interaction.
