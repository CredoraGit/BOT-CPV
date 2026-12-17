/** Every call to our own server goes through here. */

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const OFFLINE = 'The server cannot be reached. Check your connection and try again.';

interface Options {
  body?: unknown;
  /** Automatic refreshes do not count as activity, so an unattended screen still signs out. */
  background?: boolean;
}

async function request(method: string, path: string, options: Options): Promise<Response> {
  const headers: Record<string, string> = { 'X-Requested-With': 'cpv' };
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';
  if (options.background) headers['X-Background'] = '1';

  let response: Response;
  try {
    response = await fetch(`/api/app${path}`, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    throw new ApiError(0, OFFLINE);
  }
  if (!response.ok) {
    if (response.status === 401) window.dispatchEvent(new Event('cpv:signed-out'));
    const reply = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const message = typeof reply?.detail === 'string' ? reply.detail : 'Something went wrong. Please try again.';
    throw new ApiError(response.status, message);
  }
  return response;
}

export async function api<T = void>(method: string, path: string, options: Options = {}): Promise<T> {
  const response = await request(method, path, options);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

/** Saves a file from our server, under the name the server gives it. */
export async function download(path: string, body?: unknown): Promise<void> {
  const response = await request(body === undefined ? 'GET' : 'POST', path, { body });
  const name = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') ?? '')?.[1];
  const address = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = address;
  link.download = name ?? 'export.xlsx';
  link.click();
  // The browser needs the address a little longer to start saving.
  setTimeout(() => URL.revokeObjectURL(address), 10_000);
}

export const errorMessage = (error: unknown) =>
  error instanceof ApiError ? error.message : 'Something went wrong. Please try again.';
