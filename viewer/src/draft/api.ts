/** Calls to the Stambh3D server that served this page. */

export class ApiError extends Error {
  constructor(message: string, public status = 0, public detail: unknown = null) { super(message); }
}

/** Call the Stambh3D server that served this page. A page with no server behind it (the Vite dev
 *  server, a static copy of the viewer) answers with HTML or an error page, which is reported as
 *  "no server" rather than as a parse error. */
export async function apiJson<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const noServer = 'this copy of Stambh3D has no server behind it, and SAVE, PROJECTS, DXF underlays, AUTOFRAME and DESIGN need one. '
    + 'EXPORT downloads the project instead. For the full app, run `p2s serve` and open http://127.0.0.1:8765/viewer/';
  let r: Response;
  try {
    const form = body instanceof FormData;
    r = await fetch(path, {
      method,
      headers: body && !form ? { 'content-type': 'application/json' } : undefined,
      body: form ? body : body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(noServer);
  }
  if (!(r.headers.get('content-type') ?? '').includes('json')) throw new ApiError(noServer, r.status);
  const j = await r.json();
  if (!r.ok) {
    const d = j?.detail;
    const msg = typeof d === 'string' ? d : d?.message ?? `the server answered ${r.status}`;
    throw new ApiError(r.status === 404 && /^Not Found$/.test(msg) ? noServer : msg, r.status, d);
  }
  return j as T;
}

/** POST a JSON body and take the answer as a file (the plan DXF export). Same "no server" wording as apiJson. */
export async function apiBlob(path: string, body: unknown): Promise<{ blob: Blob; filename: string }> {
  const noServer = 'this copy of Stambh3D has no server behind it, and exporting a DXF needs one. '
    + 'For the full app, run `p2s serve` and open http://127.0.0.1:8765/viewer/';
  let r: Response;
  try {
    r = await fetch(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
  } catch {
    throw new ApiError(noServer);
  }
  if (!r.ok) {
    const ct = r.headers.get('content-type') ?? '';
    const j = ct.includes('json') ? await r.json().catch(() => null) : null;
    const d = j?.detail;
    throw new ApiError(typeof d === 'string' && !/^Not Found$/.test(d) ? d : r.status === 404 ? noServer : `the server answered ${r.status}`, r.status, d);
  }
  const m = /filename="([^"]+)"/.exec(r.headers.get('content-disposition') ?? '');
  return { blob: await r.blob(), filename: m?.[1] ?? 'plan.dxf' };
}

/** Upload one file as multipart form data. */
export async function apiUpload<T>(path: string, file: File): Promise<T> {
  const fd = new FormData();
  fd.append('file', file, file.name);
  return apiJson<T>(path, 'POST', fd);
}
