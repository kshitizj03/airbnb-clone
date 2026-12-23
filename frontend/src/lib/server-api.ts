import { ApiError } from "./api";

const backend = process.env.BACKEND_URL || "http://127.0.0.1:8000";

/** Server-side read of a public endpoint. Good answers are cached for 5 minutes, failures never are. */
export async function serverApi<T>(path: string, timeoutMs: number): Promise<T> {
  const res = await fetch(`${backend}${path}`, { next: { revalidate: 300 }, signal: AbortSignal.timeout(timeoutMs) });
  if (!res.ok) throw new ApiError(res.status, "upstream_error", `The API answered ${res.status}.`);
  return res.json();
}
