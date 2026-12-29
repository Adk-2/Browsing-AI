import { useEffect, useState } from 'react';
import { api, ApiError, terminal } from './api';
import type { Job, Progress } from './api';

type Connection = 'connecting' | 'connected' | 'reconnecting' | 'finished' | 'disconnected';

function progress(data: string, jobId: string): Progress {
  const value: unknown = JSON.parse(data);
  if (typeof value !== 'object' || value === null || !('job_id' in value) || value.job_id !== jobId ||
      !('event_id' in value) || !Number.isSafeInteger(value.event_id) ||
      !('state' in value) || !['queued', 'running', 'completed', 'failed', 'cancelled'].includes(String(value.state)) ||
      !('kind' in value) || typeof value.kind !== 'string') throw new Error('Invalid progress event');
  return value as Progress;
}

export function useJob(jobId: string) {
  const [job, setJob] = useState<Job | null>(null);
  const [events, setEvents] = useState<Progress[]>([]);
  const [connection, setConnection] = useState<Connection>('connecting');
  const [notice, setNotice] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    let cursor: number | undefined;
    let failures = 0;
    let timer: ReturnType<typeof setTimeout>;
    const updateSnapshot = async () => {
      const current = await api<Job>(`/jobs/${jobId}`, { signal });
      setJob(current);
      return current;
    };
    const run = async (): Promise<void> => {
      try {
        await updateSnapshot();
        // Fetch streaming supports Last-Event-ID and exposes 410/429 responses.
        const response = await fetch(`/jobs/${jobId}/events`, {
          signal, cache: 'no-store', headers: cursor === undefined ? {} : { 'Last-Event-ID': String(cursor) }
        });
        if (response.status === 410) {
          cursor = undefined;
          setEvents([]);
          setNotice('Older progress expired. Showing the retained event history.');
          timer = setTimeout(() => void run(), 250);
          return;
        }
        if (response.status === 204) {
          const current = await updateSnapshot();
          if (terminal(current.state)) { setConnection('finished'); return; }
          throw new Error('Stream closed');
        }
        if (!response.ok || !response.body) throw new Error('Stream unavailable');
        setConnection('connected');
        failures = 0;
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let doneJob = false;
        try {
          while (!signal.aborted) {
            const chunk = await reader.read();
            if (chunk.done) break;
            buffer += decoder.decode(chunk.value, { stream: true }).replaceAll('\r\n', '\n');
            let boundary: number;
            while ((boundary = buffer.indexOf('\n\n')) >= 0) {
              const frame = buffer.slice(0, boundary);
              buffer = buffer.slice(boundary + 2);
              const lines = frame.split('\n');
              const kind = lines.find(line => line.startsWith('event:'))?.slice(6).trim();
              if (kind === 'heartbeat') continue;
              if (kind === 'history_expired') {
                cursor = undefined;
                setEvents([]);
                setNotice('Older progress expired. Reconnecting to retained events.');
                throw new Error('Expired progress');
              }
              const data = lines.filter(line => line.startsWith('data:')).map(line => line.slice(5).trimStart()).join('\n');
              if (!data) continue;
              const event = progress(data, jobId);
              if (cursor !== undefined && event.event_id <= cursor) continue;
              cursor = event.event_id;
              setEvents(previous => [...previous.filter(e => e.event_id !== event.event_id), event].sort((a, b) => a.event_id - b.event_id).slice(-100));
              // Snapshot may already be terminal; replay must never move it backward.
              setJob(previous => previous && event.event_id >= previous.last_event_id ? {
                ...previous, state: event.state, last_event_id: event.event_id,
                task_id: event.task_id ?? previous.task_id, error_code: event.error_code
              } : previous);
              if (terminal(event.state)) doneJob = true;
            }
            if (buffer.length > 65536) throw new Error('Oversized progress frame');
          }
        } finally {
          await reader.cancel().catch(() => undefined);
        }
        if (doneJob) { await updateSnapshot(); setConnection('finished'); return; }
        throw new Error('Stream interrupted');
      } catch (error: unknown) {
        if (signal.aborted) return;
        if (error instanceof ApiError && error.status === 404) {
          setNotice('This job is no longer retained by the server. Browser history may still contain its task.');
          setConnection('disconnected');
          return;
        }
        setConnection('reconnecting');
        timer = setTimeout(() => void run(), Math.min(15000, 1000 * 2 ** Math.min(failures++, 4)));
      }
    };
    setConnection('connecting');
    void run();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [jobId, attempt]);

  return { job, events, connection, notice, reconnect: () => setAttempt(value => value + 1) };
}
