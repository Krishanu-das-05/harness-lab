import { useEffect, useState } from "react";
import type { RunSummary } from "./types";

/** `static` builds read the JSON snapshot from `harness export` (no server, no demo/assistant). */
export const STATIC = import.meta.env.MODE === "static";

const BASE = import.meta.env.BASE_URL.replace(/\/$/, "");

/** `/api/runs/abc` -> `/data/api/runs/abc.json` in static mode; unchanged otherwise. */
export function resolveUrl(path: string, staticMode = STATIC): string {
  let decoded: string;
  try { decoded = decodeURIComponent(path.split("?")[0]); }
  catch { throw new ApiError(400, "Invalid data path."); }
  if (!decoded.startsWith("/api/") || path.length > 2048 ||
      decoded.includes("\\") || decoded.includes("//") || decoded.split("/").includes("..")) {
    throw new ApiError(400, "Invalid data path.");
  }
  if (!staticMode) return path;
  const clean = path.split("?")[0];
  return `${BASE}/data${clean}.json`;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function parse<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    throw new ApiError(resp.status, resp.status === 404
      ? "This recording is not in the published snapshot."
      : "The data could not be loaded. Please try again.");
  }
  return resp.json() as Promise<T>;
}

export async function getJson<T>(path: string): Promise<T> {
  return parse<T>(await fetch(resolveUrl(path), { headers: { Accept: "application/json" } }));
}

export async function getRunIndex(path: string): Promise<RunSummary[]> {
  if (STATIC) return getJson<RunSummary[]>(path);
  const runs: RunSummary[] = [];
  for (let offset = 0; offset < 10_000; offset += 200) {
    const page = await getJson<RunSummary[]>(`${path}${path.includes("?") ? "&" : "?"}limit=200&offset=${offset}`);
    if (!Array.isArray(page)) throw new ApiError(502, "Invalid recording index.");
    runs.push(...page);
    if (page.length < 200) return runs;
  }
  throw new ApiError(502, "The recording index is larger than supported.");
}

export async function postJson<T>(path: string, body: unknown): Promise<T> {
  if (STATIC) throw new ApiError(404, "not available on the static site");
  return parse<T>(
    await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body),
    }),
  );
}

export type Loadable<T> = { data: T | null; error: string | null; loading: boolean };

export function useApi<T>(path: string | null, load?: (path: string) => Promise<T>): Loadable<T> & { reload: () => void } {
  const [state, setState] = useState<Loadable<T>>({ data: null, error: null, loading: !!path });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) return;
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    (load ? load(path) : getJson<T>(path))
      .then((data) => alive && setState({ data, error: null, loading: false }))
      .catch((e: Error) => alive && setState({ data: null, error: e.message, loading: false }));
    return () => {
      alive = false;
    };
  }, [path, tick, load]);
  return { ...state, reload: () => setTick((t) => t + 1) };
}
