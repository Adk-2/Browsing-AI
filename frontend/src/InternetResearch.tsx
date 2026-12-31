import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { api, date, label, message, post } from './api';

interface Failure { stage: string; code: string; source_id: string | null; url: string | null; provider_status: number | null }
interface Usage {
  search_requests: number; search_credits: number | null; synthesis_requests: number; correction_requests: number;
  usage_unknown_requests: number; total_tokens: number; pages_attempted: number; pages_fetched: number;
  search_ms: number; fetch_ms: number; synthesis_ms: number; active_ms: number;
}
interface Candidate { id: string; title: string; url: string; snippet: string }
interface Discovery { run_id: string; status: string; candidates: Candidate[]; failures: Failure[]; usage: Usage; search_query: string }
interface Status { available: boolean; blockers: string[] }
interface Result {
  run_id: string; status: string; failures: Failure[]; usage: Usage; quotation_validation: string;
  limitations: string[];
  answer: null | { abstained: boolean; claims: { text: string; evidence: { text: string; citation_ids: string[] }[] }[];
    unanswered: string[]; limitations: string[] };
  references: { citation_id: string; source_id: string; title: string; source_url: string; retrieved_at: string }[];
}

function Failures({ rows }: { rows: Failure[] }) {
  return rows.length ? <div className="error" role="alert"><strong>Execution failures</strong><ul>{rows.map((row, i) =>
    <li key={i}>{label(row.stage)}: {label(row.code)}{row.provider_status && <> (provider HTTP {row.provider_status})</>}{row.url && <> — <a href={row.url} target="_blank" rel="noopener noreferrer">{row.url}</a></>}</li>)}</ul></div> : null;
}
function UsageSummary({ usage }: { usage: Usage }) {
  return <div className="notice">Search requests: {usage.search_requests} · Search credits: {usage.search_credits ?? 'not reported'} ·
    Synthesis requests: {usage.synthesis_requests} · Corrective requests: {usage.correction_requests} ·
    Reported tokens: {usage.total_tokens} · Unknown-usage requests: {usage.usage_unknown_requests} ·
    Pages fetched: {usage.pages_fetched}/{usage.pages_attempted}<br />
    Search: {usage.search_ms.toFixed(0)} ms · Fetch: {usage.fetch_ms.toFixed(0)} ms ·
    Synthesis: {usage.synthesis_ms.toFixed(0)} ms · Active execution: {usage.active_ms.toFixed(0)} ms (excludes source-review time)</div>;
}

export function InternetResearch() {
  const [status, setStatus] = useState<Status | null>(null);
  const [question, setQuestion] = useState('');
  const [domains, setDomains] = useState('');
  const [activate, setActivate] = useState(false);
  const [approval, setApproval] = useState(false);
  const [discovery, setDiscovery] = useState<Discovery | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [submitted, setSubmitted] = useState('');
  const [consumed, setConsumed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api<Status>('/research/internet/status', { signal: controller.signal }).then(setStatus)
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(message(e)); });
    return () => controller.abort();
  }, []);

  async function search(event: FormEvent) {
    event.preventDefault();
    if (busy || !activate || !question.trim()) return;
    setBusy('Searching for candidate sources…'); setError(''); setDiscovery(null); setResult(null);
    setSelected([]); setApproval(false); setConsumed(false); setSubmitted(question.trim());
    try { setDiscovery(await post<Discovery>('/research/internet/search', {
      question: question.trim(), activate_live: true, public_data_only: true,
      source_domains: domains.split(',').map(value => value.trim().toLowerCase()).filter(Boolean),
    })); }
    catch (e: unknown) { setError(message(e)); }
    finally { setBusy(''); }
  }
  async function approve() {
    if (!discovery || busy || !approval || !selected.length || consumed) return;
    setBusy('Fetching approved pages and constructing a cited answer…'); setError(''); setConsumed(true);
    try { setResult(await post<Result>('/research/internet/answer', {
      run_id: discovery.run_id, candidate_ids: selected, approve_sources: true, public_data_only: true,
    })); }
    catch (e: unknown) { setError(`${message(e)} This run will not automatically retry. Start a new search if necessary.`); }
    finally { setBusy(''); }
  }
  return <div className="page-column internet-research">
    <section className="intro"><span className="eyebrow">INTERNET RESEARCH</span><h1>Ask. Review sources.<br />Read a supported answer.</h1>
      <p>One Tavily search, up to three approved page reads, one Groq synthesis and at most one corrective request.</p></section>
    <section className="card composer"><h2>Research the public internet</h2>
      {status && !status.available && <div className="notice" role="status">Live research is blocked: {status.blockers.map(label).join(', ')}.
        Configure server-side WEBWEAVER_LIVE_RESEARCH=1, TAVILY_API_KEY, GROQ_API_KEY and GROQ_MODEL, then restart the server. Never enter keys here.</div>}
      <form onSubmit={event => void search(event)}>
        <label htmlFor="internet-question">Internet research question</label>
        <textarea id="internet-question" required maxLength={1000} rows={4} disabled={!!busy} value={question}
          onChange={event => setQuestion(event.target.value)} placeholder="Ask a public research question" />
        <label htmlFor="source-domains">Source domains (optional)</label>
        <input id="source-domains" value={domains} maxLength={1000} disabled={!!busy}
          onChange={event => setDomains(event.target.value)} placeholder="Up to six comma-separated public domains" />
        <p className="small">Restrict discovery to publishers you choose. Domains do not authorize fetching; each URL still needs approval.</p>
        <label className="check"><input type="checkbox" checked={activate} disabled={!!busy} onChange={event => setActivate(event.target.checked)} />
          Activate live research. My question is public and contains no private data. Send it to Tavily and approved public evidence to Groq; API usage may be billable.</label>
        <div className="composer-footer"><span className="small">No provider calls occur until you submit. No automatic retries.</span>
          <button className="primary" disabled={!!busy || !activate || !question.trim()}>Search for sources</button></div>
      </form>
    </section>
    {error && <div className="error" role="alert">{error}</div>}
    {busy && <div className="card loading" role="status">{busy}</div>}
    {discovery && <section className="card"><div className="card-heading"><h2>Review candidate sources</h2><span className="badge">{label(discovery.status)}</span></div>
      <p>{submitted}</p><Failures rows={discovery.failures} />
      {discovery.search_query && <p className="small">Discovery query: {discovery.search_query}</p>}
      <p className="notice">Discovery titles and snippets are untrusted and have not been verified. Review reliability and applicable website restrictions, then select up to three exact URLs. Only selected pages may be fetched for this run. Approval expires after 15 minutes. Robots and access restrictions still apply.</p>
      <div className="candidate-list">{discovery.candidates.map(candidate => <article key={candidate.id}>
        <label className="check"><input type="checkbox" checked={selected.includes(candidate.id)}
          disabled={!!busy || consumed || (selected.length >= 3 && !selected.includes(candidate.id))}
          onChange={event => { setApproval(false); setSelected(ids => event.target.checked ? [...ids, candidate.id] : ids.filter(id => id !== candidate.id)); }} />
          <strong>{candidate.title}</strong></label>
        <a href={candidate.url} target="_blank" rel="noopener noreferrer">{candidate.url}</a>
        <p className="small">Unverified discovery snippet: {candidate.snippet}</p></article>)}</div>
      {discovery.status === 'awaiting_approval' && <>
        <label className="check"><input type="checkbox" checked={approval} disabled={!!busy || consumed || !selected.length} onChange={event => setApproval(event.target.checked)} />
          I reviewed these sources and applicable restrictions. Approve only the selected URLs for this run and permit synthesis from their public page content.</label>
        <button className="primary" onClick={() => void approve()} disabled={!!busy || consumed || !approval || !selected.length}>Fetch approved sources and answer</button>
      </>}
      {!result && <UsageSummary usage={discovery.usage} />}
    </section>}
    {result && <section className="card results" aria-labelledby="internet-answer-title">
      <div className="card-heading"><h2 id="internet-answer-title">Synthesized answer</h2><span className="badge">{label(result.status)}</span></div>
      <Failures rows={result.failures} />
      {result.answer?.abstained && <p className="notice">The fetched evidence did not support an answer.</p>}
      {result.answer?.claims.map((claim, index) => <article className="research-claim" key={index}>
        <p>{claim.text}</p><details><summary>Supporting evidence for claim {index + 1}</summary>
          {claim.evidence.map((quote, q) => <div key={q}><blockquote>{quote.text}</blockquote>
            {quote.citation_ids.map(id => { const ref = result.references.find(r => r.citation_id === id); return ref &&
              <p className="small" key={id}><a href={ref.source_url} target="_blank" rel="noopener noreferrer">{ref.title}</a> · Retrieved {date(ref.retrieved_at)}<br /><code>{id}</code></p>; })}</div>)}
        </details>
      </article>)}
      {!!result.answer?.unanswered.length && <><h3>Unanswered portions</h3><ul>{result.answer.unanswered.map((text, i) => <li key={i}>{text}</li>)}</ul></>}
      <h3>Sources cited</h3><ul>{Array.from(new Map(result.references.map(ref => [ref.source_id, ref])).values()).map(ref =>
        <li key={ref.source_id}><a href={ref.source_url} target="_blank" rel="noopener noreferrer">{ref.title}</a><p className="small">{ref.source_url}</p></li>)}</ul>
      <h3>Limitations</h3><ul>{[...result.limitations, ...(result.answer?.limitations ?? [])].map((text, i) => <li key={i}>{text}</li>)}</ul>
      <p className="notice">Quotation validation: {label(result.quotation_validation)}. Semantic correctness is not independently assessed. This run is consumed; resubmitting it cannot spend more credits.</p>
      <UsageSummary usage={result.usage} /><p className="small">Research results stay in this session. No research content is written to browser-task history.</p>
    </section>}
  </div>;
}
