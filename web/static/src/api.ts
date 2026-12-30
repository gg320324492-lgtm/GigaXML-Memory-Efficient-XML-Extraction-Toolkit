import type {
  Candidate,
  ConfigMapping,
  DocumentInfo,
  DonePayload,
  ExtractStart,
  HistoryConfig,
  HistoryReport,
  JobSnapshot,
  LogLine,
  MemSample,
  PathEntry,
  ProgressPayload,
  SampleResult,
  Settings,
  StatePayload,
} from "./types";

const TOKEN_KEY = "gigaxml-web-token";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function readToken(): string | null {
  try {
    const url = new URL(window.location.href);
    const fromQuery = url.searchParams.get("token");
    if (fromQuery) {
      try {
        sessionStorage.setItem(TOKEN_KEY, fromQuery);
      } catch {
        /* private mode: the query token still works for this page */
      }
      url.searchParams.delete("token");
      window.history.replaceState(null, "", url.pathname + url.search + url.hash);
      return fromQuery;
    }
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const token = readToken();
  const headers: Record<string, string> = {};
  if (token) headers["X-GigaXML-Token"] = token;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    throw new ApiError(0, error instanceof Error ? error.message : "network error");
  }
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const message =
      payload && typeof payload === "object" && "error" in payload
        ? String((payload as { error: unknown }).error)
        : `HTTP ${response.status}`;
    throw new ApiError(response.status, message);
  }
  return payload as T;
}

export function fetchState(): Promise<StatePayload> {
  return request<StatePayload>("GET", "/api/state");
}

export function openDocument(path: string): Promise<DocumentInfo> {
  return request<DocumentInfo>("POST", "/api/open", { path });
}

export function removeRecent(path: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>("POST", "/api/recent/remove", { path });
}

export function startInspect(path: string): Promise<{ job_id: string; source: string }> {
  return request<{ job_id: string; source: string }>("POST", "/api/inspect", { path });
}

export function generateConfig(
  candidate: Candidate,
  options?: { inferTypes?: boolean; source?: string; paths?: PathEntry[] },
): Promise<{ config: ConfigMapping; yaml: string; warnings: string[] }> {
  const body: Record<string, unknown> = { candidate };
  if (options?.paths) body.paths = options.paths;
  if (options?.inferTypes) {
    body.infer_types = true;
    if (options.source) body.source = options.source;
  }
  return request("POST", "/api/configs/generate", body);
}

export function validateConfig(
  config: ConfigMapping,
): Promise<{ ok: boolean; config?: ConfigMapping; yaml?: string; error?: string }> {
  return request("POST", "/api/configs/validate", { config });
}

export function parseConfigText(
  text: string,
): Promise<{ ok: boolean; config?: ConfigMapping; yaml?: string; error?: string }> {
  return request("POST", "/api/configs/parse", { text });
}

export function saveConfig(
  name: string,
  config: ConfigMapping,
): Promise<{ name: string; path: string; yaml: string; config: ConfigMapping }> {
  return request("POST", "/api/configs", { name, config });
}

export function loadConfig(
  name: string,
): Promise<{ name: string; text: string; config: ConfigMapping | null; error: string | null }> {
  return request("POST", "/api/configs/load", { name });
}

export function deleteConfig(name: string): Promise<{ ok: boolean }> {
  return request("POST", "/api/configs/delete", { name });
}

export function updateSettings(changes: Partial<Settings>): Promise<{ settings: Settings }> {
  return request("POST", "/api/settings", changes);
}

export function samplePreview(
  source: string,
  config: ConfigMapping,
  limit: number,
): Promise<SampleResult> {
  return request("POST", "/api/sample", { source, config, limit });
}

export interface ExtractRequest {
  source: string;
  config: ConfigMapping;
  out_dir: string;
  output_name?: string;
  format: string;
  batch_size: number;
  on_error?: string;
  checkpoint_every?: number | null;
  resume?: boolean;
  total?: number | null;
}

export function startExtract(payload: ExtractRequest): Promise<ExtractStart> {
  return request("POST", "/api/extract", payload);
}

export function stopJob(jobId: string): Promise<JobSnapshot> {
  return request("POST", "/api/jobs/stop", { job_id: jobId });
}

export function getJob(jobId: string): Promise<JobSnapshot> {
  return request("GET", `/api/jobs/${encodeURIComponent(jobId)}`);
}

export function listJobs(): Promise<{ jobs: JobSnapshot[] }> {
  return request("GET", "/api/jobs");
}

export function historyReport(directory: string): Promise<HistoryReport> {
  return request("POST", "/api/history/report", { directory });
}

export function forgetHistory(directory: string): Promise<{ ok: boolean }> {
  return request("POST", "/api/history/forget", { directory });
}

export function historyConfig(directory: string): Promise<HistoryConfig> {
  return request("POST", "/api/history/config", { directory });
}

export interface StreamHandlers {
  onState?: (data: { state: string }) => void;
  onProgress?: (data: ProgressPayload) => void;
  onLog?: (data: LogLine) => void;
  onMem?: (data: MemSample) => void;
  onDone?: (data: DonePayload) => void;
  onError?: (message: string) => void;
}

export function streamJob(jobId: string, handlers: StreamHandlers): () => void {
  const token = readToken() ?? "";
  const url = `/api/jobs/${encodeURIComponent(jobId)}/stream?token=${encodeURIComponent(token)}`;
  const source = new EventSource(url);
  let finished = false;

  const parse = (event: Event): unknown => {
    try {
      return JSON.parse((event as MessageEvent).data as string);
    } catch {
      return null;
    }
  };

  source.addEventListener("state", (event) => {
    const data = parse(event) as { state?: string } | null;
    if (data?.state) handlers.onState?.({ state: data.state });
  });
  source.addEventListener("progress", (event) => {
    const data = parse(event) as ProgressPayload | null;
    if (data) handlers.onProgress?.(data);
  });
  source.addEventListener("log", (event) => {
    const data = parse(event) as LogLine | null;
    if (data) handlers.onLog?.(data);
  });
  source.addEventListener("mem", (event) => {
    const data = parse(event) as MemSample | null;
    if (data) handlers.onMem?.(data);
  });
  source.addEventListener("done", (event) => {
    const data = parse(event) as DonePayload | null;
    finished = true;
    source.close();
    if (data) handlers.onDone?.(data);
  });
  source.onerror = () => {
    if (finished) return;
    if (source.readyState === EventSource.CLOSED) {
      handlers.onError?.("connection lost");
    }
  };
  return () => {
    finished = true;
    source.close();
  };
}
