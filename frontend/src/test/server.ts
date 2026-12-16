import { vi } from 'vitest';

type Reply = unknown | ((body: any) => unknown);
interface Call {
  key: string;
  body: any;
  headers: Record<string, string>;
}

export class Refusal {
  readonly status: number;
  readonly detail: string;
  constructor(status: number, detail: string) {
    this.status = status;
    this.detail = detail;
  }
}

const state = (next_step: string, user: unknown = null) => ({ next_step, user });
export const LOGIN = state('LOGIN');
export const step = (name: string) => state(name);
export const ADMIN = state('DONE', { id: 1, name: 'IT Lead', is_admin: true, process_count: 0 });
export const USER = state('DONE', { id: 2, name: 'QA Manager — Cards', is_admin: false, process_count: 2 });

/** Stands in for our server. Keys look like "POST /auth/login". Returns the calls it received. */
export function fakeServer(replies: Record<string, Reply>) {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    const key = `${options.method} ${url.replace('/api/app', '')}`;
    const body = options.body ? JSON.parse(options.body as string) : undefined;
    calls.push({ key, body, headers: options.headers as Record<string, string> });
    if (!(key in replies)) throw new Error(`Unexpected call: ${key}`);
    const found = replies[key];
    const reply = typeof found === 'function' ? found(body) : found;
    if (reply instanceof Refusal) return Response.json({ detail: reply.detail }, { status: reply.status });
    return reply === undefined ? new Response(null, { status: 204 }) : Response.json(reply);
  });
  return calls;
}
