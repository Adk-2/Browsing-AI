# Knowledge ingestion and retrieval (Milestone 13)

Milestone 13.1 adds an **opt-in** failure-analysis and evidence-selection experiment.
The original functions/demo described here remain unchanged by default. Read
[the failure-analysis guide](FAILURE_ANALYSIS.md) for frozen development/held-out
labels, oracle experiments, measured comparisons and known selector regressions.

This package stores explicitly approved research separately from sanitized agent
history. It adds no API routes, job states, browser permissions, model changes or
agent execution steps. SQLite remains the history default; the existing optional
PostgreSQL history repository and Redis learning experiment are unchanged.

## Run locally

From the repository with its virtual environment activated:

```powershell
python -m knowledge.demo --db .local/knowledge-demo.sqlite3 --output .local/milestone13-evaluation.json
python -m knowledge.demo --evaluate-only --db .local/knowledge-demo.sqlite3 --output .local/milestone13-rebuild-evaluation.json
python -m unittest discover -s tests -v
python -m database_learning.run_tests
```

The first command starts a loopback-only synthetic HTML server, ingests its 14
approved sources twice, closes the browser batches and server, reopens the corpus,
evaluates 25 questions and prints an extractive quotation. It never calls an LLM.
Without `--db`, it uses a temporary database removed when the demonstration exits.
`--evaluate-only` reads an existing corpus without fetching any pages. A new demo
server uses a new ephemeral port, so rerunning ingestion against an existing
database can create a new source-metadata version. Use evaluate-only to repeat
measurements without changing that corpus.

The last command requires the existing local PostgreSQL/Redis setup described in
[the database guide](../memory/ADVANCED_DATABASES.md). Stop those containers with
the existing Compose `stop` command; retain their volumes. Knowledge needs neither
server. Generated corpora and measurement JSON belong in ignored `.local/`.

## Files and public entry points

| File | Responsibility and functions |
| --- | --- |
| `__init__.py` | Package marker; importing it opens no databases, browsers or models. |
| `models.py` | Frozen Pydantic document, chunk, source, search-hit and ingestion-result models; frozen chunk/corpus settings; `validate_search` bounds queries, scores and top-k; `KnowledgeError` carries a fixed safe code. |
| `policy.py` | `StoragePolicy` validates explicit source-ID/exact-URL grants through the existing `URLPolicy`; `permits` checks both identity and URL. Default policy approves nothing. |
| `chunking.py` | `normalize` makes NFC/newline-normalized content; `digest` produces SHA-256 identifiers; `make_chunks` constructs bounded overlapping whitespace-word windows and offsets. |
| `store.py` | `KnowledgeStore`, schema statements, transaction context manager, `put`, `_set_head`, `get_document`, `get_chunk`, `revision`, `snapshot`, `stats`; row conversion helpers reconstruct typed models. |
| `ingestion.py` | `KnowledgeIngestor.ingest` asynchronously reads approved HTML through the existing `AsyncBatchReader`, then stores each successful result independently. |
| `retrieval.py` | `tokens`, `unit_vector`, minimal `Retriever.search` protocol and `TfidfRetriever` with `refresh` and `search`. No labels or answer keys enter retrieval. |
| `evidence.py` | Evidence/quotation/answer schemas; `serialize_context`, `prepare_context`, `validate_quotes`, `extractive_answer`; optional caller-owned `GenerationAdapter.prepare`. |
| `semantic.py` | Optional local-files-only experimental retriever and availability check. Dependencies/model are absent here: this path is unverified, not a demonstrated semantic implementation. |
| `fixtures.py` | Loads authored JSON fixtures and provides `corpus_server`, a managed loopback HTTP fixture with explicit storage grants. Only demos/tests use it. |
| `evaluation.py` | `evaluate` measures source-level retrieval, latency and separate quotation-grounding checks, including per-question failures. |
| `demo.py` | `demonstrate` and CLI `main` connect local ingestion, persistent reopening, evaluation and an offline extractive example. |
| `../requirements-semantic.txt` | Optional dependencies only; not installed or added to mandatory requirements. No new mandatory dependency. |
| `../tests/fixtures/knowledge/corpus.json` | Fourteen synthetic relevant, irrelevant, conflicting and malicious-instruction documents. |
| `../tests/fixtures/knowledge/questions.json` | Twenty-five independently authored questions and source relevance labels. |
| `../tests/test_knowledge_store.py` | Persistence, atomicity, concurrency, limits, grants and real local HTML ingestion/update tests. |
| `../tests/test_knowledge_retrieval.py` | Hand-calculated cosine check, rank/order/refresh/reopen tests, evaluation arithmetic and optional semantic availability/integration test. |
| `../tests/test_knowledge_evidence.py` | Budgets, quotes, conflicts, forged citations, malicious data and mocked existing LLM adapter tests. |
| `../diagnostics/milestone-13-report.md` | Actual measurements, validation scope, failed cases and limitations. |

## Approval, schemas and limits

Reading authorization and storage approval are distinct checks. A caller provides
a stable `Source(source_id, url)` and an explicit `StoragePolicy({source_id: url})`.
The same grant configures the default reader's existing exact-URL policy; a supplied
reader can be stricter. Unapproved sources are rejected before reading. Calling
`store.put` also checks storage approval, so direct writes cannot bypass that gate.
This code adds no public crawler or client-supplied URL endpoint. Approval is a
caller responsibility, not a content sensitivity classifier.

`Source` bounds the identity to 128 characters and URL to 2048. `Document` preserves
identity, exact source URL, title, aware UTC retrieval timestamp, normalized content
SHA-256, version, content and chunk settings. `Chunk` preserves immutable ID,
document/version, zero-based position, half-open word and character offsets, text
and its SHA-256. `IndexedChunk` adds source attribution; `SearchHit` adds a finite
cosine score between zero and one. Pydantic rejects extra fields and assignment.

Default limits are 100,000 UTF-8 document bytes, 100 distinct documents, 4,000,000
retained payload bytes, 1,000 chunks per version, 10,000 retained chunks, 20 versions
per source and 32 sources per ingestion call. Titles are at most 300 characters;
empty documents are rejected. `CorpusLimits` can be explicitly configured with
bounded positive integers. Retained payload counts content, duplicated chunk text,
title, source ID and URL across **all versions**. SQLite row/index overhead is not
included; separate row/version limits bound growth. Limit rejection preserves the
old active version. There is no automatic pruning or destructive cleanup API.

Research text is intentionally persisted verbatim after normalization. It is not
history redaction output and must never be put in the agent history database.
Errors use fixed codes without document contents or database exception details.
The default corpus is `.local/knowledge.sqlite3`. Opening an existing foreign
database, including `agent.db`, is rejected before schema writes; tests check that
the history file remains byte-identical. Knowledge has its own schema marker/version
1 and refuses unsupported versions. Future schema changes need explicit migrations.

## Chunking, identities and updates

`normalize` applies NFC, converts CRLF/CR to LF and strips outer whitespace. Body
hashes use that normalized UTF-8 content. Chunking finds `\S+` word spans, then takes
windows of `size_words` with step `size_words - overlap_words`. Defaults are 80/20;
size is 1–1000 and overlap is nonnegative and strictly smaller. The last window
ends at the final word; there is no redundant trailing window. Character offsets
refer to Python Unicode characters in stored normalized text, not bytes or model
tokens. The expected chunk count is checked before constructing the windows.

Document ID is SHA-256 of `source:` plus the stable caller-supplied source ID.
Chunk ID hashes document ID, version, position and chunk hash. Identical text from
different sources keeps both attributions. Within one source, identical normalized
content, title, URL and chunk settings reuses a version; a hash match is also checked
against actual content. An unchanged active version updates its last-checked time
without changing its retrieval timestamp, chunks or index revision. Returning to
a historical identical state reactivates that immutable version; otherwise version
numbers increase monotonically. Chunk settings and source metadata changes also
produce versions. IDs identify snapshots within a corpus, not global provenance
across independently edited databases.

## SQLite connections, queries and atomic replacement

Each operation opens its own SQLite connection, enables foreign keys, explicitly
begins a transaction, commits on success, rolls back on any failure and closes in
`finally`. Writes use `BEGIN IMMEDIATE` to serialize competing writers before
checking limits/deduplication; reads use `BEGIN` for a consistent snapshot. SQLite
acquisition has a five-second timeout. No synchronous Playwright objects enter
these connections or threads.

| Table | Purpose and constraints |
| --- | --- |
| `knowledge_meta` | Singleton component marker, schema version and monotonic active-index revision. |
| `knowledge_versions` | Append-only document versions; composite primary key `(document_id, version)` and unique `(source_id, version)`. Stores original retrieval timestamp and retained payload count. |
| `knowledge_heads` | One source's active version and latest check timestamp; unique document ID; composite foreign key to a stored version. |
| `knowledge_chunks` | Immutable chunks with unique ID and `(document_id, version, position)`; composite foreign key to their document version. |

Initialization inspects `sqlite_master`, validates the marker, then uses
`CREATE TABLE/INDEX IF NOT EXISTS` and `INSERT OR IGNORE` inside one transaction.
`put` selects the source head and matching content/metadata, checks document count,
next version, summed payload and chunk count, then inserts a version and its chunks.
`_set_head` upserts the active pointer and check timestamp and increments the revision
only when active indexed data changes. All of those writes commit together.
No old chunks are deleted: replacing the **active index** is an atomic pointer
change, preserving old citations and user data. A failed insert/head update rolls
back everything. Trigger-based failure and synchronized concurrent-reader tests
verify that readers see complete old or complete new snapshots.

`get_document` joins the head for the active document or selects an explicit
historical version. `get_chunk` joins chunks to version metadata and resolves an
active or historical citation after removing its `K-` prefix. `revision` reads the
singleton counter. `snapshot` reads that revision and joins only active heads,
versions and chunks in one read transaction, ordered by source ID then position.
`stats` counts heads, retained versions/chunks and summed payload. Every data value
uses SQL placeholders; table names/statements are fixed code. Primary/unique indexes
serve identities, versions and joins; `knowledge_content(document_id,content_hash)`
serves repeated-ingestion matching. There is no query-plan performance claim for
this small corpus.

## Async ingestion and resource flow

`ingest` consumes at most the batch limit plus one input, validates `Source` models
and filters explicit storage grants. Its first `await` calls the unchanged async
reader's `read_batch` for approved URLs. That reader owns one isolated browser per
batch, each operation's own page/context, semaphore, navigation/operation timeouts
and cancellation cleanup. All browser objects stay on its event loop. Ordered reader
results are checked against input URLs. Individual navigation failures become
`read_failed` outcomes and do not discard successful independent documents.

For each success, `await asyncio.to_thread(store.put, ...)` moves only a SQLite
operation into a standard worker thread; that operation creates and closes its own
connection. The await yields the event loop while storage completes. Knowledge
errors become per-document safe rejection codes. This is atomic per document,
not per entire batch. If a caller cancels while a threaded write has begun, that
transaction can still finish; already committed documents remain. This does not
alter existing background job cancellation semantics.

Document byte limits apply **after** the existing reader has fetched/extracted HTML.
The unchanged reader can buffer a large response before storage rejects it. This
milestone does not claim streaming network byte quotas or arbitrary website safety.
The controlled fixture server has known tiny bodies and escaped HTML, runs its
`serve_forever` in one thread, and always shuts down, closes and joins in its context
manager. Its temporary URLs cease serving after the demo; persisted content snapshots
and citations remain resolvable through the corpus.

## Retrieval calculation and index lifecycle

Tokenization uses Unicode NFKC/casefold and word/number matches, excluding underscores,
a fixed general English stopword list and single nondigit letters. Negation remains.
There is no stemming, synonym expansion, learned relevance or question-specific rule.
For each chunk and term, with corpus chunk count `N` and term document frequency `df`:

```text
tf = 1 + ln(term_count)
idf = 1 + ln((1 + N) / (1 + df))
weight = tf * idf
unit_weight = weight / sqrt(sum(weight**2))
cosine(query, chunk) = sum(query_unit[t] * chunk_unit[t])
```

Query weights use the same vocabulary/IDF. Unknown query terms are discarded. Empty,
stopword-only, empty-corpus and out-of-vocabulary queries return no hits. Default
minimum score is 0.1, configurable; positive scores below it are excluded. This is
a similarity threshold, not a calibrated answerability probability. Top-k defaults
to 3 and is bounded 1–20; queries are bounded to 1000 characters. Sorting is descending
score, then source ID, chunk position and chunk ID for deterministic ties.

The initial index is rebuilt from persistent active chunks into sparse Python dicts.
`refresh` checks the corpus revision on each meaningful search; a changed revision
loads an atomic snapshot and rebuilds IDF/vectors. A reentrant lock protects a
retriever's refresh/search swap. Empty query shortcuts need no refresh. Independent
retrievers/processes each observe the persisted revision. A writer committing just
after a snapshot can make one search use the preceding valid snapshot; the next
search refreshes. Immutable old chunks keep those citations valid. Duplicate ingestion
does not rebuild. `force=True` is used to measure cold in-memory index construction;
no serialized index or stale vectors survive restart. The minimal `Retriever`
protocol requires only `search(query, top_k=...)`, allowing future implementations.

This TF-IDF baseline follows standard smoothed IDF/sublinear-TF normalization
([formula reference](https://scikit-learn.org/stable/modules/feature_extraction.html#tfidf-term-weighting));
it uses no scikit-learn dependency.

## Evidence, answers and untrusted data

`prepare_context` accepts at most 20 hits, requires a default score of 0.15 and
80% of non-stopword query terms present in candidate text, then packs at most five
chunks into a 6000-character JSON context. These are configurable bounds, not a
claim of semantic sufficiency. A binary search finds the longest excerpt prefix
that fits the whole serialized payload including query, metadata and notice; term
coverage is checked again after truncation. Budgets are characters, not LLM tokens.
An empty/insufficient/budget-exhausted context carries an explicit abstention reason.

Each `EvidenceItem` has a stable `K-<full chunk ID>` citation, source identity, URL,
title, version, retrieval time, position, excerpt and truncation flag. JSON encoding
and a fixed `UNTRUSTED_EVIDENCE_JSON` notice mark all research as data. Documents
can contain commands or conflicting claims; neither executes. `extractive_answer`
ranks existing sentences by query-term overlap and returns at most three exact
quotations, one per source, or abstains. It preserves conflicting quotations with
distinct sources; it does not decide which is true or generate a combined conclusion.

`validate_quotes` rejects unknown/duplicate IDs, fabricated text and misattribution:
each quote must be an exact substring of **every** cited excerpt. The optional
`GenerationAdapter` accepts an already configured existing `LLMClient`; it does not
create one. It sends a fixed system instruction and bounded evidence as user data,
without tools, and permits only strict bounded JSON `abstain`/`quotes` output.
Tool calls, extra fields (including reasoning), malformed output, invalid citations
and unsupported quotes are rejected; errors yield safe abstention codes. During
tests its SDK is entirely mocked. Callers own any future explicit live authorization,
transport lifecycle and generation budget. This adapter prepares validated quotations,
not unrestricted prose; exact quotation support does not prove factual truth,
semantic relevance or successful prompt-injection prevention for arbitrary models.

## Optional semantic experiment

`sentence_transformers`, PyTorch and a configured MiniLM model are unavailable in
this environment. No package installation, model download, remote embedding call,
semantic comparison or hybrid retrieval was performed. One real semantic test is
explicitly skipped. The optional adapter is experimental and unverified here.

If dependencies and a trusted model are explicitly installed/provided later, pass
an existing local directory with `--semantic-model` or
`BROWSING_AI_SENTENCE_MODEL_PATH`. The loader requires local configuration, CPU,
`local_files_only=True`, safetensors and `trust_remote_code=False`; there is no model
download command or remote embedding fallback. It normalizes embeddings, uses cosine
similarity and the same corpus revision/citation interface, then evaluates on the
same questions. Consult the library's
[local loading options](https://sbert.net/docs/package_reference/sentence_transformer/model.html)
when intentionally enabling this path. Availability checks do not establish model
compatibility; the optional real test must pass before claiming semantic support.

## Evaluation and practical limits

Corpus text and relevance labels were authored independently before the first
measurement. The 25 questions include exact keywords, paraphrases, multiple sources,
conflicting sources and four unanswerable questions. Production retrieval imports
neither these labels nor answers; no ranking/threshold was tuned after seeing results.
All 14 evaluation documents fit the default 80-word window (14 active chunks);
separate tests exercise overlapping multi-chunk documents and updates.

Evaluation retrieves up to 20 chunks, deduplicates sources in rank order, and computes
Precision@3 and Recall@3 against source labels for the 21 answerable questions.
Precision divides by 3 even if fewer hits exist. MRR uses the first relevant source
within the returned candidate set. Empty relevance sets are excluded from P/R/MRR
and reported separately. This is source-level evaluation, not chunk-level qrels.
`perf_counter` measures cold in-memory rebuild separately from each whole warm search,
including revision reads; mean/median/nearest-rank p95 describe this small local run,
not general throughput. Answer evaluation separately checks citation membership,
exact quote support, source-label precision and abstentions. None measures full
semantic answer correctness. Read [the report](../diagnostics/milestone-13-report.md)
for the measured failure and false-abstention cases.

Limits include lexical vocabulary/morphology mismatch, superficial matches to
unanswerable queries, conservative answer coverage, unresolved source conflicts,
full index rebuilds and linear scanning, synchronous small SQLite snapshots and
post-fetch ingestion limits. There is no PostgreSQL knowledge backend, vector DB,
API/UI integration, multi-hop synthesis, public crawling or automatic corpus purge.
