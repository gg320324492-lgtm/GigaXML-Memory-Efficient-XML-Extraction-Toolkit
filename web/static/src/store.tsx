import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from "react";

import {
  ApiError,
  deleteConfig,
  fetchState,
  forgetHistory,
  generateConfig,
  getJob,
  historyConfig,
  historyReport,
  listJobs,
  loadConfig,
  openDocument,
  readToken,
  removeRecent,
  samplePreview,
  saveConfig,
  startExtract,
  startInspect,
  stopJob,
  streamJob,
  updateSettings,
  validateConfig,
} from "./api";
import {
  draftToMapping,
  emptyDraft,
  mappingToDraft,
  newId,
  validateDraft,
  type DraftValidation,
} from "./config";
import {
  basename,
  dirname,
  documentStem,
  formatDuration,
  formatNumber,
  formatRate,
  joinPath,
} from "./format";
import { makeTranslator, type Translate } from "./i18n";
import { draftSummaryText, localizeBackendMessage } from "./localize";
import type {
  Candidate,
  ConfigDraft,
  DocumentInfo,
  HistoryEntry,
  HistoryReport,
  InspectReport,
  JobSnapshot,
  Lang,
  LogLine,
  MemSample,
  OutputFormat,
  PathEntry,
  ProgressPayload,
  SampleResult,
  StatePayload,
  Theme,
} from "./types";

export type Page = "open" | "structure" | "fields" | "preview" | "export" | "run" | "history";

export const PAGE_ORDER: Page[] = ["open", "structure", "fields", "preview", "export", "run"];

export interface ExportSettings {
  outDir: string;
  outputName: string;
  format: OutputFormat;
  batchSize: number;
  checkpointEvery: number | null;
  resume: boolean;
}

export interface Toast {
  id: string;
  message: string;
  kind: "ok" | "bad";
}

interface WorkbenchValue {
  token: string | null;
  authError: boolean;
  loadError: string | null;
  lang: Lang;
  t: Translate;
  toggleLang: () => void;
  theme: Theme;
  toggleTheme: () => void;
  state: StatePayload | null;
  refreshState: () => Promise<StatePayload | null>;
  page: Page;
  navigate: (page: Page) => void;
  toasts: Toast[];
  toast: (message: string, kind?: "ok" | "bad") => void;
  dismissToast: (id: string) => void;

  doc: DocumentInfo | null;
  openPath: (path: string) => Promise<DocumentInfo | null>;
  removeRecentEntry: (path: string) => Promise<void>;

  report: InspectReport | null;
  reportPath: string | null;
  inspectState: string;
  inspectLogs: string[];
  inspectError: string | null;
  inspectJobId: string | null;
  selectedCandidate: number;
  setSelectedCandidate: (index: number) => void;
  runInspect: (path?: string) => Promise<void>;
  stopInspect: () => Promise<void>;
  generateFromCandidate: (
    candidate: Candidate,
    options?: { inferTypes?: boolean; source?: string; paths?: PathEntry[] },
  ) => Promise<void>;

  draft: ConfigDraft;
  setDraft: Dispatch<SetStateAction<ConfigDraft>>;
  configName: string;
  setConfigName: (name: string) => void;
  configYaml: string;
  configError: string | null;
  configValid: boolean;
  draftValidation: DraftValidation;
  loadSavedConfig: (name: string) => Promise<void>;
  saveCurrentConfig: (name?: string) => Promise<boolean>;
  deleteSavedConfig: (name: string) => Promise<void>;

  preview: SampleResult | null;
  previewLoading: boolean;
  previewError: string | null;
  previewLimit: number;
  setPreviewLimit: (limit: number) => void;
  previewView: "table" | "jsonl";
  setPreviewView: (view: "table" | "jsonl") => void;
  previewKey: string | null;
  previewAttemptKey: string;
  runSample: () => Promise<void>;

  exportSettings: ExportSettings;
  setExportSettings: Dispatch<SetStateAction<ExportSettings>>;
  startRun: () => Promise<void>;
  jobStarting: boolean;

  job: JobSnapshot | null;
  jobId: string | null;
  jobState: string;
  jobProgress: ProgressPayload | null;
  jobLogs: LogLine[];
  jobMem: MemSample[];
  jobError: string | null;
  jobReport: Record<string, unknown> | null;
  jobResult: Record<string, unknown> | null;
  jobMeta: Record<string, unknown>;
  stopCurrentJob: () => Promise<void>;
  resumeFromHistory: (entry: HistoryEntry) => Promise<void>;

  historyReport: HistoryReport | null;
  historyReportError: string | null;
  openHistoryReport: (directory: string) => Promise<void>;
  closeHistoryReport: () => void;
  forgetHistoryEntry: (directory: string) => Promise<void>;
}

const WorkbenchContext = createContext<WorkbenchValue | null>(null);

function pageFromHash(): Page {
  const raw = window.location.hash.replace(/^#/, "");
  const valid: Page[] = ["open", "structure", "fields", "preview", "export", "run", "history"];
  return (valid as string[]).includes(raw) ? (raw as Page) : "open";
}

function safeLocalGet(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeLocalSet(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    /* storage unavailable: the server settings still persist the choice */
  }
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function WorkbenchProvider({ children }: { children: ReactNode }) {
  const [token] = useState<string | null>(() => readToken());
  const [authError, setAuthError] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [state, setState] = useState<StatePayload | null>(null);
  const [lang, setLang] = useState<Lang>("zh");
  const [theme, setTheme] = useState<Theme>("light");
  const [page, setPage] = useState<Page>(() => pageFromHash());
  const [toasts, setToasts] = useState<Toast[]>([]);

  const [doc, setDoc] = useState<DocumentInfo | null>(null);
  const [report, setReport] = useState<InspectReport | null>(null);
  const [reportPath, setReportPath] = useState<string | null>(null);
  const [inspectState, setInspectState] = useState("idle");
  const [inspectLogs, setInspectLogs] = useState<string[]>([]);
  const [inspectError, setInspectError] = useState<string | null>(null);
  const [inspectJobId, setInspectJobId] = useState<string | null>(null);
  const [selectedCandidate, setSelectedCandidate] = useState(0);

  const [draft, setDraft] = useState<ConfigDraft>(() => emptyDraft());
  const [configName, setConfigName] = useState("");
  const [configYaml, setConfigYaml] = useState("");
  const [configError, setConfigError] = useState<string | null>(null);
  const [configValid, setConfigValid] = useState(false);

  const [preview, setPreview] = useState<SampleResult | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewLimit, setPreviewLimit] = useState(20);
  const [previewView, setPreviewView] = useState<"table" | "jsonl">("table");
  const [previewKey, setPreviewKey] = useState<string | null>(null);
  const [previewAttemptKey, setPreviewAttemptKey] = useState("");

  const [exportSettings, setExportSettings] = useState<ExportSettings>({
    outDir: "",
    outputName: "",
    format: "csv",
    batchSize: 1000,
    checkpointEvery: null,
    resume: false,
  });
  const [jobStarting, setJobStarting] = useState(false);

  const [job, setJob] = useState<JobSnapshot | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobState, setJobState] = useState("idle");
  const [jobProgress, setJobProgress] = useState<ProgressPayload | null>(null);
  const [jobLogs, setJobLogs] = useState<LogLine[]>([]);
  const [jobMem, setJobMem] = useState<MemSample[]>([]);
  const [jobError, setJobError] = useState<string | null>(null);
  const [jobReport, setJobReport] = useState<Record<string, unknown> | null>(null);
  const [jobResult, setJobResult] = useState<Record<string, unknown> | null>(null);
  const [jobMeta, setJobMeta] = useState<Record<string, unknown>>({});

  const [historyReportValue, setHistoryReportValue] = useState<HistoryReport | null>(null);
  const [historyReportError, setHistoryReportError] = useState<string | null>(null);

  const t = useMemo(() => makeTranslator(lang), [lang]);
  const tRef = useRef(t);
  tRef.current = t;
  const langRef = useRef(lang);
  langRef.current = lang;
  const draftValidation = useMemo(() => validateDraft(draft), [draft]);
  const initializedRef = useRef(false);
  const autoOutDirRef = useRef("");
  const inspectStreamRef = useRef<(() => void) | null>(null);
  const jobStreamRef = useRef<(() => void) | null>(null);
  const validateSeq = useRef(0);
  const jobsLoadedRef = useRef(false);

  const toast = useCallback((message: string, kind: "ok" | "bad" = "ok") => {
    const id = newId("toast");
    setToasts((prev) => [...prev, { id, message, kind }].slice(-4));
  }, []);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const localizedError = useCallback(
    (error: unknown) => localizeBackendMessage(errorText(error), langRef.current),
    [],
  );

  const navigate = useCallback((next: Page) => {
    setPage(next);
    try {
      window.history.replaceState(null, "", `#${next}`);
    } catch {
      /* ignore */
    }
    window.scrollTo(0, 0);
  }, []);

  useEffect(() => {
    const onHash = () => setPage(pageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    document.documentElement.lang = lang === "en" ? "en" : "zh-CN";
  }, [lang]);

  const refreshState = useCallback(async (): Promise<StatePayload | null> => {
    try {
      const next = await fetchState();
      setState(next);
      setLoadError(null);
      setAuthError(false);
      return next;
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setAuthError(true);
      } else {
        setLoadError(localizeBackendMessage(errorText(error), langRef.current));
      }
      return null;
    }
  }, []);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    void refreshState().then((next) => {
      if (cancelled || !next || initializedRef.current) return;
      initializedRef.current = true;
      const storedLang = safeLocalGet("gigaxml-web-lang");
      const storedTheme = safeLocalGet("gigaxml-web-theme");
      const nextLang: Lang =
        storedLang === "en" || storedLang === "zh"
          ? storedLang
          : next.settings_saved
            ? next.settings.language
            : "zh";
      const systemDark =
        typeof window.matchMedia === "function" &&
        window.matchMedia("(prefers-color-scheme: dark)").matches;
      const nextTheme: Theme =
        storedTheme === "dark" || storedTheme === "light"
          ? storedTheme
          : next.settings_saved
            ? next.settings.theme === "system"
              ? systemDark
                ? "dark"
                : "light"
              : next.settings.theme
            : "light";
      setLang(nextLang);
      setTheme(nextTheme);
      setExportSettings((current) => ({
        ...current,
        format: next.settings.format,
        batchSize: next.settings.batch_size,
      }));
    });
    return () => {
      cancelled = true;
    };
  }, [token, refreshState]);

  const toggleLang = useCallback(() => {
    setLang((current) => {
      const next: Lang = current === "zh" ? "en" : "zh";
      safeLocalSet("gigaxml-web-lang", next);
      void updateSettings({ language: next }).catch(() => undefined);
      return next;
    });
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme((current) => {
      const next: Theme = current === "light" ? "dark" : "light";
      safeLocalSet("gigaxml-web-theme", next);
      void updateSettings({ theme: next }).catch(() => undefined);
      return next;
    });
  }, []);

  // -- documents ---------------------------------------------------------

  const openPath = useCallback(
    async (path: string): Promise<DocumentInfo | null> => {
      try {
        const info = await openDocument(path);
        setDoc(info);
        if (reportPath !== info.path) {
          setReport(null);
          setReportPath(null);
          setSelectedCandidate(0);
          setInspectError(null);
          setInspectState("idle");
          setInspectLogs([]);
        }
        setConfigName((current) => current || documentStem(info.name));
        setExportSettings((current) => {
          const auto = joinPath(dirname(info.path), "gigaxml-out");
          if (!current.outDir || current.outDir === autoOutDirRef.current) {
            autoOutDirRef.current = auto;
            return { ...current, outDir: auto };
          }
          return current;
        });
        void refreshState();
        return info;
      } catch (error) {
        toast(localizedError(error), "bad");
        return null;
      }
    },
    [localizedError, refreshState, reportPath, toast],
  );

  const removeRecentEntry = useCallback(
    async (path: string) => {
      try {
        await removeRecent(path);
        await refreshState();
      } catch (error) {
        toast(localizedError(error), "bad");
      }
    },
    [localizedError, refreshState, toast],
  );

  // -- inspect -----------------------------------------------------------

  const runInspect = useCallback(
    async (path?: string) => {
      const target = path ?? doc?.path;
      if (!target) return;
      inspectStreamRef.current?.();
      setInspectState("starting");
      setInspectLogs([]);
      setInspectError(null);
      setReport(null);
      setReportPath(null);
      setSelectedCandidate(0);
      try {
        const started = await startInspect(target);
        setInspectJobId(started.job_id);
        inspectStreamRef.current = streamJob(started.job_id, {
          onState: (data) => setInspectState(data.state),
          onLog: (data) => setInspectLogs((prev) => [...prev, data.line].slice(-120)),
          onDone: (data) => {
            setInspectState(data.state);
            void getJob(started.job_id)
              .then((snapshot) => {
                if (snapshot.report) {
                  setReport(snapshot.report as unknown as InspectReport);
                  setReportPath(target);
                  setSelectedCandidate(0);
                }
                if (snapshot.error) {
                  setInspectError(localizeBackendMessage(snapshot.error, langRef.current));
                }
              })
              .catch((error) => setInspectError(localizedError(error)));
          },
          onError: (message) => {
            setInspectError(localizeBackendMessage(message, langRef.current));
            setInspectState("failed");
          },
        });
      } catch (error) {
        setInspectError(localizedError(error));
        setInspectState("failed");
      }
    },
    [doc?.path, localizedError],
  );

  const stopInspect = useCallback(async () => {
    if (!inspectJobId) return;
    try {
      await stopJob(inspectJobId);
    } catch (error) {
      toast(localizedError(error), "bad");
    }
  }, [inspectJobId, localizedError, toast]);

  const generateFromCandidate = useCallback(
    async (
      candidate: Candidate,
      options?: { inferTypes?: boolean; source?: string; paths?: PathEntry[] },
    ) => {
      try {
        const result = await generateConfig(candidate, options);
        setDraft(mappingToDraft(result.config));
        setConfigName((current) => current || documentStem(doc?.name ?? "config"));
        if (result.warnings.length > 0) toast(result.warnings[0], "bad");
        navigate("fields");
      } catch (error) {
        toast(localizedError(error), "bad");
      }
    },
    [doc?.name, localizedError, navigate, toast],
  );

  // -- config validation -------------------------------------------------

  useEffect(() => {
    const empty =
      !draft.record.trim() && draft.fields.length === 0 && draft.namespaces.length === 0;
    if (empty) {
      setConfigYaml("");
      setConfigError(null);
      setConfigValid(false);
      return;
    }
    if (!draftValidation.ok) {
      validateSeq.current += 1;
      setConfigYaml("");
      setConfigError(null);
      setConfigValid(false);
      return;
    }
    const seq = ++validateSeq.current;
    setConfigValid(false);
    const timer = window.setTimeout(() => {
      const mapping = draftToMapping(draft);
      validateConfig(mapping)
        .then((result) => {
          if (validateSeq.current !== seq) return;
          if (result.ok && result.yaml !== undefined) {
            setConfigYaml(result.yaml);
            setConfigError(null);
            setConfigValid(true);
          } else {
            setConfigError(
              localizeBackendMessage(result.error ?? "invalid config", langRef.current),
            );
            setConfigValid(false);
          }
        })
        .catch((error) => {
          if (validateSeq.current !== seq) return;
          setConfigError(localizedError(error));
          setConfigValid(false);
        });
    }, 220);
    return () => window.clearTimeout(timer);
  }, [draft, draftValidation, localizedError]);

  const loadSavedConfig = useCallback(
    async (name: string) => {
      try {
        const loaded = await loadConfig(name);
        if (loaded.config) {
          setDraft(mappingToDraft(loaded.config));
          setConfigName(loaded.name);
          toast(tRef.current("fields.loaded", { name: loaded.name }), "ok");
          void refreshState();
        } else {
          toast(
            localizeBackendMessage(loaded.error ?? "could not parse config", langRef.current),
            "bad",
          );
        }
      } catch (error) {
        toast(localizedError(error), "bad");
      }
    },
    [localizedError, refreshState, toast],
  );

  const saveCurrentConfig = useCallback(
    async (name?: string): Promise<boolean> => {
      const target = (name ?? configName).trim();
      if (!target) {
        toast(tRef.current("fields.configName"), "bad");
        return false;
      }
      const validation = validateDraft(draft);
      if (!validation.ok) {
        toast(draftSummaryText(tRef.current, validation), "bad");
        return false;
      }
      try {
        const saved = await saveConfig(target, draftToMapping(draft));
        setConfigName(saved.name);
        setConfigYaml(saved.yaml);
        setConfigError(null);
        setConfigValid(true);
        await refreshState();
        toast(tRef.current("fields.saved", { name: saved.name }), "ok");
        return true;
      } catch (error) {
        toast(localizedError(error), "bad");
        return false;
      }
    },
    [configName, draft, localizedError, refreshState, toast],
  );

  const deleteSavedConfig = useCallback(
    async (name: string) => {
      try {
        await deleteConfig(name);
        await refreshState();
        toast(tRef.current("fields.deleted", { name }), "ok");
      } catch (error) {
        toast(localizedError(error), "bad");
      }
    },
    [localizedError, refreshState, toast],
  );

  // -- preview -----------------------------------------------------------

  const runSample = useCallback(async () => {
    if (!doc) return;
    const validation = validateDraft(draft);
    if (!validation.ok) {
      setPreviewError(draftSummaryText(tRef.current, validation));
      return;
    }
    if (!configValid) {
      setPreviewError(configError ?? tRef.current("fields.invalid", { msg: "" }));
      return;
    }
    const mapping = draftToMapping(draft);
    const key = JSON.stringify({ source: doc.path, config: mapping, limit: previewLimit });
    setPreviewAttemptKey(key);
    setPreviewLoading(true);
    setPreviewError(null);
    try {
      const result = await samplePreview(doc.path, mapping, previewLimit);
      setPreview(result);
      setPreviewKey(key);
    } catch (error) {
      setPreviewError(localizedError(error));
      setPreview(null);
      setPreviewKey(null);
    } finally {
      setPreviewLoading(false);
    }
  }, [configError, configValid, doc, draft, localizedError, previewLimit]);

  // -- extraction --------------------------------------------------------

  const attachJob = useCallback(
    (id: string) => {
      jobStreamRef.current?.();
      jobStreamRef.current = streamJob(id, {
        onState: (data) => setJobState(data.state),
        onProgress: (data) => {
          setJobProgress(data);
          const totalText = data.total ? formatNumber(data.total) : "?";
          const vars = {
            records: formatNumber(data.records),
            total: totalText,
            rate: formatRate(data.throughput),
          };
          setJobLogs((prev) =>
            [
              ...prev,
              {
                ts: Date.now() / 1000,
                stream: "system",
                line: tRef.current("run.logProgress", vars),
                code: "run.logProgress",
                vars,
              },
            ].slice(-400),
          );
        },
        onLog: (data) =>
          setJobLogs((prev) => [...prev, data].slice(-400)),
        onMem: (data) => setJobMem((prev) => [...prev, data].slice(-1200)),
        onDone: (data) => {
          setJobState(data.state);
          setJobError(
            data.error ? localizeBackendMessage(data.error, langRef.current) : null,
          );
          void getJob(id)
            .then((snapshot) => {
              setJob(snapshot);
              setJobState(snapshot.state);
              setJobError(
                snapshot.error
                  ? localizeBackendMessage(snapshot.error, langRef.current)
                  : null,
              );
              setJobReport(snapshot.report);
              setJobResult(snapshot.result);
              setJobProgress(snapshot.progress ?? null);
              setJobMem(snapshot.mem ?? []);
              setJobMeta((prev) => ({ ...prev, ...snapshot.meta }));
              const report = snapshot.report;
              const rows = typeof report?.rows === "number" ? report.rows : null;
              const elapsed =
                typeof report?.elapsed_seconds === "number"
                  ? report.elapsed_seconds
                  : data.elapsed_seconds;
              let code: string;
              let vars: Record<string, string | number>;
              if (snapshot.state === "finished") {
                code = "run.logFinished";
                vars = {
                  rows: formatNumber(rows ?? 0),
                  elapsed: formatDuration(elapsed),
                };
              } else if (snapshot.state === "cancelled") {
                code = "run.logCancelled";
                vars = {};
              } else {
                code = "run.logFailed";
                vars = {
                  message: snapshot.error
                    ? localizeBackendMessage(snapshot.error, langRef.current)
                    : "",
                };
              }
              setJobLogs((prev) =>
                [
                  ...prev,
                  {
                    ts: Date.now() / 1000,
                    stream: "system",
                    line: tRef.current(code, vars),
                    code,
                    vars,
                  },
                ].slice(-400),
              );
              void refreshState();
            })
            .catch(() => undefined);
        },
        onError: (message) =>
          setJobError(localizeBackendMessage(message, langRef.current)),
      });
    },
    [refreshState],
  );

  const startRun = useCallback(async () => {
    if (!doc) return;
    const validation = validateDraft(draft);
    if (!validation.ok) {
      toast(draftSummaryText(tRef.current, validation), "bad");
      return;
    }
    if (!configValid) {
      toast(tRef.current("export.invalidConfig", { msg: configError ?? "" }), "bad");
      return;
    }
    if (!exportSettings.outDir.trim()) {
      toast(tRef.current("export.outDirRequired"), "bad");
      return;
    }
    setJobStarting(true);
    try {
      const mapping = draftToMapping(draft);
      const total =
        report && reportPath === doc.path
          ? (report.candidates[selectedCandidate]?.count ?? null)
          : null;
      const started = await startExtract({
        source: doc.path,
        config: mapping,
        out_dir: exportSettings.outDir.trim(),
        output_name: exportSettings.outputName.trim() || undefined,
        format: exportSettings.format,
        batch_size: exportSettings.batchSize,
        checkpoint_every: exportSettings.checkpointEvery,
        resume: exportSettings.resume,
        total,
      });
      setJobId(started.job_id);
      setJobState("starting");
      setJobProgress(null);
      setJobLogs([
        {
          ts: Date.now() / 1000,
          stream: "system",
          line: tRef.current("run.logStarted", { source: doc.name }),
          code: "run.logStarted",
          vars: { source: doc.name },
        },
      ]);
      setJobMem([]);
      setJobError(null);
      setJobReport(null);
      setJobResult(null);
      setJob(null);
      setJobMeta({
        source: doc.path,
        output: started.output,
        report_path: started.report_path,
        out_dir: started.out_dir,
        format: started.format,
        checkpointing: started.checkpointing,
        checkpoint_every: exportSettings.checkpointEvery,
        resume: exportSettings.resume,
        on_error: mapping.on_error ?? "abort",
      });
      navigate("run");
      attachJob(started.job_id);
    } catch (error) {
      toast(localizedError(error), "bad");
    } finally {
      setJobStarting(false);
    }
  }, [
    attachJob,
    configError,
    configValid,
    doc,
    draft,
    exportSettings,
    navigate,
    report,
    reportPath,
    selectedCandidate,
    toast,
  ]);

  const stopCurrentJob = useCallback(async () => {
    if (!jobId) return;
    setJobState("cancelling");
    try {
      const snapshot = await stopJob(jobId);
      setJobState(snapshot.state);
    } catch (error) {
      toast(localizedError(error), "bad");
    }
  }, [jobId, localizedError, toast]);

  const resumeFromHistory = useCallback(
    async (entry: HistoryEntry) => {
      if (!entry.checkpoint_directory) return;
      const outDir = dirname(entry.checkpoint_directory);
      const outputName = basename(entry.checkpoint_directory);
      setExportSettings((current) => ({
        ...current,
        outDir,
        outputName,
        format: (entry.output_format as OutputFormat) || current.format,
        checkpointEvery: entry.checkpoint_every ?? current.checkpointEvery,
        resume: true,
      }));
      if (entry.source) {
        try {
          const info = await openDocument(entry.source);
          setDoc(info);
        } catch (error) {
          toast(localizedError(error), "bad");
        }
      }
      try {
        const config = await historyConfig(entry.directory);
        setDraft(mappingToDraft(config.config));
        setConfigName((current) =>
          current || documentStem(entry.source ? basename(entry.source) : "config"),
        );
      } catch {
        toast(tRef.current("history.resumeNoConfig"), "bad");
      }
      navigate("export");
    },
    [localizedError, navigate, toast],
  );

  // -- history -----------------------------------------------------------

  const openHistoryReport = useCallback(async (directory: string) => {
    setHistoryReportError(null);
    try {
      const payload = await historyReport(directory);
      setHistoryReportValue(payload);
    } catch (error) {
      setHistoryReportError(localizedError(error));
    }
  }, [localizedError]);

  const closeHistoryReport = useCallback(() => {
    setHistoryReportValue(null);
    setHistoryReportError(null);
  }, []);

  const forgetHistoryEntry = useCallback(
    async (directory: string) => {
      try {
        await forgetHistory(directory);
        if (historyReportValue?.directory === directory) {
          setHistoryReportValue(null);
        }
        await refreshState();
      } catch (error) {
        toast(localizedError(error), "bad");
      }
    },
    [historyReportValue?.directory, localizedError, refreshState, toast],
  );

  // -- restore the latest extraction job after a reload ------------------

  const stateLoaded = state !== null;
  useEffect(() => {
    if (!stateLoaded || jobsLoadedRef.current) return;
    jobsLoadedRef.current = true;
    void listJobs()
      .then(({ jobs }) => {
        const latest = jobs.find((item) => item.kind === "extract");
        if (!latest) return;
        setJob(latest);
        setJobId(latest.id);
        setJobState(latest.state);
        setJobProgress(latest.progress);
        setJobLogs(latest.logs ?? []);
        setJobMem(latest.mem ?? []);
        setJobError(
          latest.error ? localizeBackendMessage(latest.error, langRef.current) : null,
        );
        setJobReport(latest.report);
        setJobResult(latest.result);
        setJobMeta(latest.meta ?? {});
        if (latest.active) attachJob(latest.id);
      })
      .catch(() => undefined);
  }, [attachJob, stateLoaded]);

  const value: WorkbenchValue = {
    token,
    authError,
    loadError,
    lang,
    t,
    toggleLang,
    theme,
    toggleTheme,
    state,
    refreshState,
    page,
    navigate,
    toasts,
    toast,
    dismissToast,
    doc,
    openPath,
    removeRecentEntry,
    report,
    reportPath,
    inspectState,
    inspectLogs,
    inspectError,
    inspectJobId,
    selectedCandidate,
    setSelectedCandidate,
    runInspect,
    stopInspect,
    generateFromCandidate,
    draft,
    setDraft,
    configName,
    setConfigName,
    configYaml,
    configError,
    configValid,
    draftValidation,
    loadSavedConfig,
    saveCurrentConfig,
    deleteSavedConfig,
    preview,
    previewLoading,
    previewError,
    previewLimit,
    setPreviewLimit,
    previewView,
    setPreviewView,
    previewKey,
    previewAttemptKey,
    runSample,
    exportSettings,
    setExportSettings,
    startRun,
    jobStarting,
    job,
    jobId,
    jobState,
    jobProgress,
    jobLogs,
    jobMem,
    jobError,
    jobReport,
    jobResult,
    jobMeta,
    stopCurrentJob,
    resumeFromHistory,
    historyReport: historyReportValue,
    historyReportError,
    openHistoryReport,
    closeHistoryReport,
    forgetHistoryEntry,
  };

  return <WorkbenchContext.Provider value={value}>{children}</WorkbenchContext.Provider>;
}

export function useWorkbench(): WorkbenchValue {
  const value = useContext(WorkbenchContext);
  if (!value) throw new Error("useWorkbench must be used inside WorkbenchProvider");
  return value;
}

