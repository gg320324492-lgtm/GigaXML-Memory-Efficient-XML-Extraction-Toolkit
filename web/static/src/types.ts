export type Lang = "zh" | "en";
export type Theme = "light" | "dark";
export type OutputFormat = "csv" | "jsonl" | "parquet";
export type OnError = "abort" | "quarantine";
export type FieldType = "string" | "int" | "float" | "decimal" | "bool" | "date";

export const FIELD_TYPES: FieldType[] = ["string", "int", "float", "decimal", "bool", "date"];
export const FORMATS: OutputFormat[] = ["csv", "jsonl", "parquet"];

export interface Settings {
  batch_size: number;
  format: OutputFormat;
  language: Lang;
  on_error: OnError;
  theme: "system" | Theme;
}

export interface DocumentInfo {
  path: string;
  name: string;
  size_bytes: number;
  size_mib: number;
  modified: string | null;
  exists: boolean;
  estimated_seconds: number;
  estimate_note: string;
}

export interface RecentEntry {
  path: string;
  name: string;
  exists: boolean;
  size_bytes: number;
  size_mib: number;
  modified: string | null;
}

export interface ConfigSummary {
  name: string;
  record: string | null;
  fields: number | null;
  error: string | null;
}

export interface HistoryEntry {
  directory: string;
  report_path: string;
  source: string | null;
  output: string | null;
  started_at: string | null;
  finished_at: string | null;
  elapsed_seconds: number | null;
  peak_rss_mb: number | null;
  rows: number | null;
  rows_total: number | null;
  rejected: number | null;
  config_hash: string | null;
  record_path: string | null;
  output_format: string | null;
  status: string | null;
  error_type: string | null;
  checkpoint_directory: string | null;
  checkpoint_every: number | null;
  records_consumed: number | null;
  complete: boolean | null;
  complete_source: string | null;
  readable: boolean;
  unreadable_reason: string | null;
  has_report: boolean;
  is_ok: boolean;
  is_known: boolean;
  can_resume: boolean;
  config_path: string | null;
  config_exists: boolean;
  config_text?: string;
}

export interface StatePayload {
  version: string;
  settings_saved: boolean;
  settings: Settings;
  recent: RecentEntry[];
  configs: ConfigSummary[];
  history: HistoryEntry[];
}

export interface Candidate {
  path: string;
  depth: number;
  score: number;
  count: number;
  repeat_score: number;
  shape_consistency: number;
  attribute_names: string[];
  child_tags: string[];
  namespaces: Record<string, string>;
  missing_namespaces: string[];
  evidence: string;
  nested_inside: string | null;
}

export interface PathEntry {
  path: string;
  depth: number;
  count: number;
  attribute_names: string[];
  child_tags: string[];
  has_children: boolean;
  dominant_shape_count: number;
  distinct_shapes: number;
  shapes_truncated: boolean;
  shape_consistency: number;
}

export interface InspectReport {
  field_kinds: Record<string, string>;
  source: string;
  input_mb: number | null;
  elements_seen: number;
  depth: { seen: number; limit: number; truncated: boolean };
  path_table: {
    tracked: number;
    limit: number;
    truncated: boolean;
    untracked_occurrences: number;
    untracked_examples: string[];
  };
  namespaces: Record<string, string>;
  shadowed_prefixes: string[];
  unmapped_namespaces: string[];
  value_sampling: { truncated: boolean };
  candidates: Candidate[];
  paths: PathEntry[];
}

export interface FieldRow {
  id: string;
  name: string;
  path: string;
  type: FieldType;
  required: boolean;
}

export interface NamespaceRow {
  id: string;
  prefix: string;
  uri: string;
}

export interface ConfigDraft {
  record: string;
  namespaces: NamespaceRow[];
  onError: OnError;
  fields: FieldRow[];
}

export interface ConfigMapping {
  version?: number;
  record: string;
  namespaces?: Record<string, string>;
  on_error?: OnError;
  fields: Record<string, { path: string; type?: FieldType; required?: boolean }>;
  schema?: string;
}

export interface SampleResult {
  headers: string[];
  rows: string[][];
  written: number;
  requested: number;
  rejected: number;
  rejected_rows: Record<string, string>[];
  note: string;
  short_of_request: boolean;
  document_exhausted: boolean;
  elapsed_seconds: number | null;
  report: Record<string, unknown> | null;
}

export interface ProgressPayload {
  records: number;
  rows: number;
  rejected: number;
  elapsed_seconds: number;
  part: number | null;
  total: number | null;
  fraction: number | null;
  throughput: number | null;
  eta_seconds: number | null;
  eta_text: string;
}

export interface LogLine {
  line: string;
  stream: string;
  ts: number;
  code?: string;
  vars?: Record<string, string | number>;
}

export interface MemSample {
  t: number;
  rss_mb: number;
}

export interface JobSnapshot {
  id: string;
  kind: string;
  label: string;
  state: string;
  active: boolean;
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
  total: number | null;
  progress: ProgressPayload | null;
  throughput: number | null;
  fraction: number | null;
  eta_seconds: number | null;
  elapsed_seconds: number;
  logs: LogLine[];
  mem: MemSample[];
  result: Record<string, unknown> | null;
  report: Record<string, unknown> | null;
  error: string | null;
  exit_code: number | null;
  killed: boolean;
  ok: boolean;
  meta: Record<string, unknown>;
  report_path: string | null;
}

export interface ExtractStart {
  job_id: string;
  kind: string;
  output: string;
  report_path: string;
  out_dir: string;
  format: string;
  checkpointing: boolean;
}

export interface HistoryConfig {
  text: string;
  config: ConfigMapping;
}

export interface HistoryReport {
  directory: string;
  report_path: string;
  text: string;
  report: Record<string, unknown> | null;
  error: string | null;
}

export interface DonePayload {
  state: string;
  exit_code: number;
  killed: boolean;
  ok: boolean;
  error: string | null;
  elapsed_seconds: number;
  peak_rss_mb: number | null;
  meta: Record<string, unknown>;
}
