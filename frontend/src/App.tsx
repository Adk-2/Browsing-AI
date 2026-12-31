import { useEffect, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { api, date, label, message, post } from './api';
import type { Action, Collection, Collections, Job, Page, Research, Task } from './api';
import { useJob } from './useJob';
import { InternetResearch } from './InternetResearch';

type Section = 'research' | 'browser' | 'history';
const titles: Record<Section, string> = { research: 'Research workspace', browser: 'Browser tasks', history: 'Task history' };

function Icon({ name }: { name: 'research' | 'browser' | 'history' | 'arrow' | 'shield' }) {
  const paths = {
    research: 'M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14Zm5-2 6 6M7 8h6M7 11h4',
    browser: 'M3 5h18v15H3zM3 9h18M6 7h.01M9 7h.01M10 13l4 2-4 2z',
    history: 'M4 5v5h5M4 10a8 8 0 1 1 1 8M12 7v5l3 2',
    arrow: 'M5 12h14M13 6l6 6-6 6',
    shield: 'M12 3 4 6v6c0 5 8 9 8 9s8-4 8-9V6zM8 12l3 3 5-6'
  };
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>;
}

function ErrorBox({ text }: { text: string }) {
  return text ? <div className="error" role="alert">{text}</div> : null;
}
function Badge({ children, tone = '' }: { children: ReactNode; tone?: string }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

function ResearchWorkspace() {
  const [mode, setMode] = useState('offline');
  return <><div className="research-mode"><label htmlFor="research-mode">Research mode</label>
    <select id="research-mode" value={mode} onChange={event => setMode(event.target.value)}>
      <option value="offline">Offline demo / approved collections</option><option value="internet">Live internet research</option>
    </select></div><div hidden={mode !== 'offline'}><OfflineResearchWorkspace /></div>
    {mode === 'internet' && <InternetResearch />}</>;
}

function OfflineResearchWorkspace() {
  const [collections, setCollections] = useState<Collection[]>([]);
  const [collectionId, setCollectionId] = useState('station-fixtures');
  const [question, setQuestion] = useState('');
  const [submitted, setSubmitted] = useState('');
  const [consent, setConsent] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [answer, setAnswer] = useState<Research | null>(null);
  const [reload, setReload] = useState(0);
  const collection = collections.find(item => item.id === collectionId);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    api<Collections>('/research/collections', { signal: controller.signal }).then(data => {
      setCollections(data.collections);
    }).catch((failure: unknown) => { if (!controller.signal.aborted) setError(message(failure)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !collection || !question.trim()) return;
    setBusy(true); setError(''); setAnswer(null); setSubmitted(question.trim());
    try {
      setAnswer(await post<Research>('/research/query', {
        question: question.trim(), collection_id: collection.id, allow_public_fetch: consent
      }));
    } catch (failure: unknown) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  return <div className="workspace-grid">
    <div className="main-column">
      <section className="intro"><span className="eyebrow">FROM QUESTION TO EVIDENCE</span>
        <h1>A clearer path to<br />your next finding.</h1>
        <p>Ask a question. Inspect the sources. Keep the evidence in view.</p>
      </section>
      <section className="card composer" aria-labelledby="question-title" aria-busy={busy}>
        <div className="card-heading"><h2 id="question-title">What would you like to explore?</h2><Badge>Extractive research</Badge></div>
        <form onSubmit={event => void submit(event)}>
          <label htmlFor="question">Research question</label>
          <textarea id="question" placeholder="e.g. What is the battery backup?" value={question}
            maxLength={1000} required rows={4} onChange={event => setQuestion(event.target.value)} aria-describedby="question-help" />
          <div className="input-hint"><span id="question-help">Questions search the selected approved collection.</span><span>{question.length}/1000</span></div>
          <label htmlFor="collection">Source collection</label>
          <select id="collection" value={collectionId} disabled={loading || busy} onChange={event => {
            setCollectionId(event.target.value); setConsent(false); setAnswer(null);
          }}>{collections.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
          {collection?.mode === 'live_public' && <label className="check"><input type="checkbox" checked={consent} disabled={busy} onChange={event => setConsent(event.target.checked)} />Allow a live public fetch from these reviewed sources for this request.</label>}
          <div className="composer-footer"><span className="small">{loading ? 'Loading approved collections…' : collection?.mode === 'live_public' ? 'Live public HTTPS · No LLM generation' : 'Offline fixtures · No external fetches or LLM calls'}</span>
            <button className="primary" disabled={busy || loading || !collection || !question.trim() || (collection.mode === 'live_public' && !consent)}>{busy ? 'Researching…' : 'Run research'}<Icon name="arrow" /></button></div>
        </form>
        <ErrorBox text={error} />
        {!loading && collections.length === 0 && <div className="empty"><p>No approved collections available.</p><button onClick={() => setReload(value => value + 1)}>Retry connection</button></div>}
      </section>
      {busy && <div className="card loading" role="status"><span className="spinner" />Retrieving evidence and validating quotations…</div>}
      {answer && <section className="card results" aria-labelledby="results-title">
        <div className="card-heading"><div><span className="eyebrow">RESEARCH RESULT</span><h2 id="results-title">{submitted}</h2></div>
          <Badge tone={answer.result.status === 'completed' ? 'green' : 'amber'}>{label(answer.result.status)}</Badge></div>
        <div className="result-meta"><span>{answer.mode === 'offline_fixture' ? 'Offline fixture-based research' : 'Live public research'}</span><span>{answer.result.elapsed_ms.toFixed(1)} ms</span><span>Session only</span></div>
        {answer.result.status === 'failed' ? <ErrorBox text={`Research could not finish: ${label(answer.result.code)}. Try again.`} /> : answer.result.answer.abstained ?
          <div className="empty" role="status"><h3>Not enough supported evidence</h3><p>The current workflow withheld an answer. Try a more direct question or a different approved collection.</p><code>{answer.result.answer.reason ?? answer.result.code}</code></div> :
          <div className="quotations">{answer.result.answer.quotes.map((quote, index) => <article className="quotation" key={index}>
            <span className="quote-number">{String(index + 1).padStart(2, '0')}</span><div><blockquote>{quote.text}</blockquote>
              {quote.citation_ids.map(id => {
                const ref = answer.result.references.find(item => item.citation_id === id);
                return <details className="citation" key={id}><summary>{ref?.title ?? 'Source reference'} <span>↗ citation details</span></summary>
                  {ref && <dl><dt>Source</dt><dd>{ref.source_id}</dd><dt>Source URL</dt><dd>{ref.source_url}</dd><dt>Version / chunk</dt><dd>{ref.version} / {ref.chunk_position}</dd><dt>Retrieved</dt><dd>{date(ref.retrieved_at)}</dd></dl>}
                  <code>{id}</code>
                </details>;
              })}</div>
          </article>)}</div>}
        <div className="notice">Quotation checks: {label(answer.result.structural_validation)}. Semantic correctness is not assessed. Sources may be incomplete or conflict.{answer.result.conflict === 'possible' && ' Possible source conflict remains unresolved.'}</div>
        <div className="result-bottom"><span className="small">Temporary corpus removed after this request. No research history is saved.</span><button className="text-button" onClick={() => { setAnswer(null); setSubmitted(''); }}>Clear result</button></div>
      </section>}
      {!answer && !busy && <section className="card getting-started"><div className="round-icon"><Icon name="research" /></div><h2>Good research starts with a source.</h2><p>Explore the synthetic station handbook to see how supported quotations and citations work.</p><div className="suggestions">{['What is the battery backup?', 'When do food deliveries arrive?', 'What is the lunar launch code?'].map(item => <button key={item} onClick={() => setQuestion(item)}>{item}<span>↗</span></button>)}</div></section>}
    </div>
    <aside className="source-column"><section className="card source-card"><div className="card-heading"><h2>Approved sources</h2><span className="count">{collection?.sources.length ?? 0}</span></div>
      <Badge tone={collection?.mode === 'live_public' ? 'amber' : 'green'}>{collection?.mode === 'live_public' ? 'Live public collection' : 'Offline fixture collection'}</Badge>
      <p>{collection?.description ?? 'Approved collections will appear when connected.'}</p>
      <details className="source-list" open><summary>View collection documents</summary><ul>{collection?.sources.map(source => <li key={source.source_id}><span className="document-icon">▤</span><div><strong>{source.title}</strong><span>{source.source_id}</span></div></li>)}</ul></details>
      <div className="footnote">Fixture URLs identify synthetic sources; they are not public document links.</div>
    </section><section className="boundary"><Icon name="shield" /><h3>Your workspace, locally.</h3><p>Research results stay in this session. Browser task history is stored separately. Live model generation is disabled.</p></section></aside>
  </div>;
}

function readJobs(): string[] {
  try {
    const data: unknown = JSON.parse(sessionStorage.getItem('webweaver-jobs') ?? '[]');
    return Array.isArray(data) ? data.filter((id): id is string => typeof id === 'string' && /^[a-f0-9-]{36}$/.test(id)).slice(0, 12) : [];
  } catch { return []; }
}

function JobCard({ id, forget }: { id: string; forget: () => void }) {
  const { job, events, connection, notice, reconnect } = useJob(id);
  const [error, setError] = useState('');
  const [cancelling, setCancelling] = useState(false);
  const [cancelled, setCancelled] = useState(false);
  async function cancel() {
    setError(''); setCancelling(true);
    try { await post<Job>(`/jobs/${id}/cancel`, {}); setCancelled(true); reconnect(); }
    catch (failure: unknown) { setError(message(failure)); reconnect(); }
    finally { setCancelling(false); }
  }
  return <article className="card job-card" aria-label={`Job ${id}`}>
    <div className="card-heading"><h2>Fixture search task</h2><Badge tone={job?.state === 'failed' ? 'amber' : 'green'}>{cancelled ? 'cancelled' : job?.state ?? 'Loading status'}</Badge></div>
    <code className="job-id">{id}</code>
    <div className="job-toolbar"><span className="small" role="status">Progress: {connection}</span><div className="button-row">
      {(job?.state === 'queued' && !cancelled) && <button onClick={() => void cancel()} disabled={cancelling}>{cancelling ? 'Cancelling…' : 'Cancel queued task'}</button>}
      {connection !== 'finished' && <button onClick={reconnect}>Reconnect progress</button>}
      {(connection === 'finished' || connection === 'disconnected') && <button onClick={forget}>Dismiss</button>}
    </div></div>
    {notice && <p className="notice">{notice}</p>}
    <ErrorBox text={error || (job?.state === 'failed' ? `Task failed: ${label(job.error_code ?? 'task_failed')}.` : '')} />
    {events.length ? <ol className="progress-list">{events.map(event => <li key={event.event_id}><span className="event-number">{event.event_id}</span><div><strong>{label(event.kind)}</strong>{event.tool_name && <span> · {label(event.tool_name)}</span>}{event.iteration !== null && <span> · step {event.iteration}</span>}<time>{date(event.timestamp)}</time></div></li>)}</ol> : <p className="small">Waiting for retained server events…</p>}
    {job?.task_id && <p className="small">Persistent task ID: <code>{job.task_id}</code></p>}
  </article>;
}

function BrowserTasks() {
  const [query, setQuery] = useState('');
  const [ids, setIds] = useState(readJobs);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => { try { sessionStorage.setItem('webweaver-jobs', JSON.stringify(ids)); } catch { /* Storage may be disabled. */ } }, [ids]);
  async function submit(event: FormEvent) {
    event.preventDefault(); if (busy) return;
    setBusy(true); setError('');
    try { const job = await post<Job>('/jobs', { query: query.trim() }); setIds(previous => [job.job_id, ...previous].slice(0, 12)); setQuery(''); }
    catch (failure: unknown) { setError(message(failure)); }
    finally { setBusy(false); }
  }
  return <div className="page-column"><section className="intro"><span className="eyebrow">CONTROLLED AUTOMATION</span><h1>A small task.<br />A visible trail.</h1><p>Run a search in the bundled local browser fixture and follow actual server progress.</p></section>
    <section className="card composer"><div className="card-heading"><h2>New browser task</h2><Badge>Local fixture only</Badge></div><p className="small">The browser fills and submits the local demo search form. Arbitrary website interactions are unavailable.</p>
      <form onSubmit={event => void submit(event)}><label htmlFor="task-query">Fixture search query</label><input id="task-query" required maxLength={200} pattern="[A-Za-z0-9][A-Za-z0-9 _\-]*" placeholder="e.g. browser research" value={query} onChange={event => setQuery(event.target.value)} aria-describedby="task-help" />
        <div className="composer-footer"><span id="task-help" className="small">Letters, numbers, spaces, underscores and hyphens. Up to 200 characters.</span><button className="primary" disabled={busy || !query.trim()}>{busy ? 'Submitting…' : 'Queue task'}<Icon name="arrow" /></button></div></form><ErrorBox text={error} /></section>
    <div className="section-heading"><h2>Session jobs</h2><span className="small">Queued jobs can be cancelled. Running jobs finish normally.</span></div>
    {ids.length === 0 && <div className="card empty"><h3>No jobs in this session</h3><p>Queue a fixture search to see the browser execution trail.</p></div>}
    {ids.map(id => <JobCard key={id} id={id} forget={() => setIds(previous => previous.filter(item => item !== id))} />)}
  </div>;
}

function ActionHistory({ task }: { task: Task }) {
  const [page, setPage] = useState<Page<Action> | null>(null);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setError('');
    api<Page<Action>>(`/tasks/${task.task_id}/actions?limit=5&offset=${offset}`, { signal: controller.signal }).then(setPage)
      .catch((failure: unknown) => { if (!controller.signal.aborted) setError(message(failure)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [task.task_id, offset]);
  return <section className="card actions" aria-busy={loading}><h2>Action metadata</h2><code>{task.task_id}</code><ErrorBox text={error} />
    {loading ? <p role="status">Loading actions…</p> : <><p className="small">Sanitized metadata. Tool arguments, page text and raw results are excluded.</p>
      {!page?.items.length ? <p>No recorded actions.</p> : <ul className="action-list">{page.items.map(action => <li key={action.action_id}><strong>{label(action.tool_name)}</strong><span>Step {action.iteration}</span><Badge>{action.execution_status}</Badge>{action.error_category && <span>{label(action.error_category)}</span>}</li>)}</ul>}
      <div className="pagination"><button disabled={offset === 0} onClick={() => setOffset(value => Math.max(0, value - 5))}>Previous actions</button><span>Page {Math.floor(offset / 5) + 1}</span><button disabled={page?.next_offset == null} onClick={() => { if (page?.next_offset != null) setOffset(page.next_offset); }}>Next actions</button></div></>}
  </section>;
}

function TaskHistory({ active }: { active: boolean }) {
  const [page, setPage] = useState<Page<Task> | null>(null);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Task | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController(); setLoading(true); setError(''); setSelected(null);
    api<Page<Task>>(`/tasks?limit=5&offset=${offset}`, { signal: controller.signal }).then(setPage)
      .catch((failure: unknown) => { if (!controller.signal.aborted) setError(message(failure)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [active, offset, reload]);
  return <div className="page-column"><section className="intro"><span className="eyebrow">A RECORD OF YOUR WORK</span><h1>Every task,<br />accounted for.</h1><p>Persistent browser task metadata from the existing local history store.</p></section>
    <div className="notice">Research questions and results are ephemeral and do not appear here. Browser goals are redacted by the server.</div>
    <section className="card history" aria-busy={loading}><div className="card-heading"><h2>Browser history</h2><button onClick={() => setReload(value => value + 1)} disabled={loading}>Refresh history</button></div><ErrorBox text={error} />
      {loading ? <p className="loading" role="status">Loading task history…</p> : !error && <>{!page?.items.length ? <div className="empty"><h3>No browser tasks recorded</h3><p>Completed and failed fixture tasks will appear here.</p></div> : <ul className="history-list">{page.items.map(task => <li key={task.task_id}><div><strong>{task.goal}</strong><time>{date(task.started_at)}</time><code>{task.task_id}</code><span className="small">{task.api_calls} model requests · {task.token_usage.total_tokens} tokens · {task.latency_ms.toFixed(0)} ms</span></div><div className="history-controls"><Badge tone={task.status === 'completed' ? 'green' : 'amber'}>{label(task.status)}</Badge><button onClick={() => setSelected(task)} aria-label={`View actions for ${task.task_id}`}>View actions</button></div></li>)}</ul>}
        <div className="pagination"><button disabled={offset === 0} onClick={() => setOffset(value => Math.max(0, value - 5))}>Previous page</button><span>Page {Math.floor(offset / 5) + 1}</span><button disabled={page?.next_offset == null} onClick={() => { if (page?.next_offset != null) setOffset(page.next_offset); }}>Next page</button></div></>}
    </section>{selected && <ActionHistory key={selected.task_id} task={selected} />}
  </div>;
}

export function App() {
  const [section, setSection] = useState<Section>('research');
  const [online, setOnline] = useState<boolean | null>(null);
  const [probe, setProbe] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const check = () => { void api<{ status: string }>('/health', { signal: controller.signal })
      .then(() => setOnline(true)).catch(() => { if (!controller.signal.aborted) setOnline(false); }); };
    check(); const timer = setInterval(check, 15000);
    return () => { clearInterval(timer); controller.abort(); };
  }, [probe]);
  return <div className="app-shell"><a className="skip" href="#main">Skip to workspace</a><aside className="sidebar">
    <div className="brand"><span className="brand-mark">W</span><div>WebWeaver<span>RESEARCH, WITH EVIDENCE.</span></div></div>
    <span className="nav-label">WORKSPACE</span><nav aria-label="Workspace">{(['research', 'browser', 'history'] as const).map(item => <button key={item} className={section === item ? 'active' : ''} aria-current={section === item ? 'page' : undefined} onClick={() => setSection(item)}><Icon name={item} />{titles[item]}<span aria-hidden="true">↗</span></button>)}</nav>
    <div className="sidebar-bottom"><span className="local-dot" />Local-first workspace<p>Approved sources.<br />Visible progress.<br />Your machine.</p><span className="version">MILESTONE 18 · WEBWEAVER</span></div>
  </aside><div className="app-body"><header className="topbar"><span>Workspace <span className="slash">/</span> <strong>{titles[section]}</strong></span><span className={`connection ${online === false ? 'offline' : ''}`} role="status"><span className="local-dot" />{online === null ? 'Connecting' : online ? 'Local server connected' : 'Server disconnected'}</span></header>
    <main id="main"><div className="workspace-topline"><span>YOUR LOCAL RESEARCH DESK</span><Badge>Live research requires activation</Badge></div>
      {online === false && <div className="error" role="alert">Local server disconnected. Your results remain in this tab. <button onClick={() => setProbe(value => value + 1)}>Retry connection</button></div>}
      <div hidden={section !== 'research'}><ResearchWorkspace /></div><div hidden={section !== 'browser'}><BrowserTasks /></div><div hidden={section !== 'history'}><TaskHistory active={section === 'history'} /></div>
      <footer>Built around evidence. Designed to stay local.<span>WebWeaver / 18</span></footer>
    </main></div></div>;
}
