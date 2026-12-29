export type JobState = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
export interface Job {
  job_id: string; state: JobState; task_id: string | null; error_code: string | null;
  oldest_event_id: number; last_event_id: number; created_at: string;
}
export interface Progress {
  event_id: number; job_id: string; kind: string; state: JobState; timestamp: string;
  task_id: string | null; iteration: number | null; tool_name: string | null;
  success: boolean | null; error_code: string | null;
}
export interface Task {
  task_id: string; goal: string; status: string; started_at: string;
  api_calls: number; latency_ms: number; token_usage: { total_tokens: number };
}
export interface Action {
  action_id: string; iteration: number; tool_name: string;
  execution_status: string; error_category: string | null;
}
export interface Page<T> { items: T[]; offset: number; next_offset: number | null; limit: number }
export interface Collection {
  id: string; name: string; description: string; mode: 'offline_fixture' | 'live_public';
  sources: { source_id: string; title: string; url: string }[];
}
export interface Collections { collections: Collection[]; generation_enabled: false }
export interface Reference {
  citation_id: string; source_id: string; source_url: string; title: string;
  version: number; retrieved_at: string; chunk_position: number;
}
export interface Research {
  collection_id: string; mode: 'offline_fixture' | 'live_public'; ephemeral: true;
  result: {
    run_id: string; status: 'completed' | 'abstained' | 'failed'; code: string;
    answer: { abstained: boolean; reason: string | null; quotes: { text: string; citation_ids: string[] }[] };
    references: Reference[]; conflict: string; structural_validation: string;
    semantic_validation: 'not_assessed'; elapsed_ms: number; model_calls: number;
  };
}

export class ApiError extends Error {
  constructor(public readonly status: number, public readonly code: string, message: string) {
    super(message);
  }
}
export function message(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Connection unavailable. Check the local server and retry.';
}
export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, { ...options, cache: 'no-store', credentials: 'same-origin' });
  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null);
    if (typeof data === 'object' && data !== null && 'error' in data) {
      const detail = data.error;
      if (typeof detail === 'object' && detail !== null && 'code' in detail && 'message' in detail &&
          typeof detail.code === 'string' && typeof detail.message === 'string') {
        throw new ApiError(response.status, detail.code, detail.message);
      }
    }
    throw new ApiError(response.status, 'request_failed', 'The local server could not complete this request.');
  }
  return response.json() as Promise<T>;
}
export function post<T>(path: string, payload: unknown): Promise<T> {
  return api<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
}
export const terminal = (state: JobState) => ['completed', 'failed', 'cancelled'].includes(state);
export const label = (text: string) => text.replaceAll('_', ' ');
export const date = (text: string) => new Date(text).toLocaleString();
