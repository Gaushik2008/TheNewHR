const TOKEN_KEY = 'thenewhr_token';
const KIND_KEY = 'thenewhr_kind';

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) || '';
}
export function getKind(): string {
  return localStorage.getItem(KIND_KEY) || '';
}
export function setSession(token: string, kind: string) {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(KIND_KEY, kind);
}
export function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(KIND_KEY);
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function api<T = any>(path: string, options: { method?: string; body?: any; form?: FormData } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (options.form) {
    body = options.form;
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.body);
  }
  let res: Response;
  try {
    res = await fetch('/api' + path, { method: options.method || (body ? 'POST' : 'GET'), headers, body });
  } catch {
    throw new ApiError('The server is not reachable. Check that it is running.', 0);
  }
  let data: any = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    if (res.status === 401 && getToken()) {
      clearSession();
    }
    let message = 'The request failed.';
    if (data && data.detail) {
      message = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
    } else if (res.status === 422) {
      message = 'Check the form fields and try again.';
    }
    throw new ApiError(message, res.status);
  }
  return data as T;
}

export const get = <T = any>(path: string) => api<T>(path);
export const post = <T = any>(path: string, body: any = {}) => api<T>(path, { method: 'POST', body });
export const put = <T = any>(path: string, body: any = {}) => api<T>(path, { method: 'PUT', body });
export const patch = <T = any>(path: string, body: any = {}) => api<T>(path, { method: 'PATCH', body });

export function formatDate(value?: string | null) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function formatTime(value?: string | null) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function label(value?: string | null) {
  if (!value) return '—';
  return value
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (m) => m.toUpperCase());
}

export function statusTone(status?: string): string {
  const s = (status || '').toLowerCase();
  if (['completed', 'graded', 'delivered', 'delivered_simulated', 'published', 'selected', 'shortlisted', 'evidence_found', 'offer_accepted', 'ok'].includes(s)) return 'badge-green';
  if (['running', 'in_progress', 'assessments_in_progress', 'awaiting_responses', 'active', 'scheduled', 'queued', 'offer_pending'].includes(s)) return 'badge-blue';
  if (['failed', 'rejected', 'cancelled', 'not_selected', 'not_shortlisted', 'requires_clarification', 'ambiguous', 'ambiguous_evidence', 'high'].includes(s)) return 'badge-red';
  if (['paused', 'draft', 'pending', 'partial', 'partial_evidence', 'hold', 'on_hold', 'no_repositories', 'unavailable', 'not_provided', 'unverified'].includes(s)) return 'badge-amber';
  return 'badge';
}
