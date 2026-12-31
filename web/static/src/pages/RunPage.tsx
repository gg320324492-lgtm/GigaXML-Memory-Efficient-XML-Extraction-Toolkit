import { useEffect, useRef } from "react";

import { EmptyState } from "../components/EmptyState";
import { MemoryChart } from "../components/MemoryChart";
import { PageHead } from "../components/PageHead";
import {
  basename,
  dirname,
  formatDuration,
  formatEta,
  formatMib,
  formatNumber,
  formatRate,
  formatTime,
} from "../format";
import { useWorkbench } from "../store";

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function str(value: unknown): string | null {
  return typeof value === "string" && value ? value : null;
}

function obj(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

export function RunPage() {
  const {
    t,
    job,
    jobId,
    jobState,
    jobProgress,
    jobLogs,
    jobMem,
    jobError,
    jobReport,
    jobMeta,
    stopCurrentJob,
    setExportSettings,
    navigate,
  } = useWorkbench();
  const logRef = useRef<HTMLDivElement>(null);
  const resultRef = useRef<HTMLDivElement>(null);
  const autoScrolledRef = useRef("");

  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [jobLogs.length]);

  useEffect(() => {
    const active = ["starting", "running", "cancelling"].includes(jobState);
    if (active || !jobId) return;
    const key = `${jobId}:${jobState}`;
    if (autoScrolledRef.current === key) return;
    autoScrolledRef.current = key;
    const timer = window.setTimeout(() => {
      resultRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    }, 160);
    return () => window.clearTimeout(timer);
  }, [jobId, jobState]);

  if (!jobId && !job) {
    return (
      <section className="page active">
        <PageHead
          eyebrow={t("run.eyebrow")}
          title={
            <>
              {t("run.title1")}
              <em>{t("run.titleEm")}</em>
              {t("run.title2")}
            </>
          }
          desc={t("run.desc")}
        />
        <EmptyState
          icon="▶"
          title={t("run.empty")}
          sub={t("run.emptySub")}
          action={
            <button className="btn primary" type="button" onClick={() => navigate("export")}>
              {t("run.goExport")}
            </button>
          }
        />
      </section>
    );
  }

  const report = jobReport ?? job?.report ?? null;
  const meta = { ...(job?.meta ?? {}), ...jobMeta };
  const progress = jobProgress ?? job?.progress ?? null;
  const records = progress?.records ?? 0;
  const rows = progress?.rows ?? 0;
  const rejected = progress?.rejected ?? 0;
  const elapsed = progress?.elapsed_seconds ?? job?.elapsed_seconds ?? 0;
  const fraction = progress?.fraction ?? job?.fraction ?? null;
  const throughput = progress?.throughput ?? job?.throughput ?? null;
  const etaSeconds = progress?.eta_seconds ?? job?.eta_seconds ?? null;
  const peakFromReport = num(report?.peak_rss_mb);
  const peakFromMem = jobMem.length ? Math.max(...jobMem.map((sample) => sample.rss_mb)) : null;
  const peak =
    peakFromReport !== null || peakFromMem !== null
      ? Math.max(peakFromReport ?? 0, peakFromMem ?? 0)
      : null;
  const checkpoint = obj(report?.checkpoint);
  const checkpointing = Boolean(meta.checkpointing) || checkpoint !== null;
  const checkpointEvery = num(meta.checkpoint_every);
  const resumedFrom = num(checkpoint?.resumed_from);
  const active = ["starting", "running", "cancelling"].includes(jobState);
  const canResume = checkpointing && checkpoint !== null && checkpoint.complete === false;
  const stateKey = `run.state.${jobState}`;
  const translatedState = t(stateKey);
  const stateLabel = translatedState === stateKey ? jobState : translatedState;
  const outputPath = str(meta.output) ?? str(report?.output);
  const reportPath = str(meta.report_path) ?? job?.report_path ?? null;
  const sourcePath = str(meta.source) ?? str(report?.source);
  const format = str(meta.format) ?? str(report?.format);
  const partialPath = str(report?.partial_path);
  const rejectedPath = str(report?.rejected_path);
  const recordsSeen = num(checkpoint?.records_consumed) ?? num(obj(report?.records)?.seen);
  const errorMessage = jobError ?? str(obj(report?.error)?.message);
  const errorType = str(obj(report?.error)?.type);
  const resultRows = num(checkpoint?.rows_this_run) ?? num(report?.rows);
  const resultElapsed = num(report?.elapsed_seconds);
  const barWidth =
    fraction !== null ? Math.min(100, Math.max(0, fraction * 100)) : jobState === "finished" ? 100 : 0;
  const indeterminate = active && fraction === null;
  const latestMem = jobMem.length ? jobMem[jobMem.length - 1].rss_mb : null;

  const etaText = active
    ? etaSeconds !== null
      ? formatEta(etaSeconds)
      : "—"
    : jobState === "finished"
      ? t("run.etaDone")
      : "—";

  return (
    <section className="page active">
      <PageHead
        eyebrow={t("run.eyebrow")}
        title={
          <>
            {t("run.title1")}
            <em>{t("run.titleEm")}</em>
            {t("run.title2")}
          </>
        }
        desc={t("run.desc")}
      />

      <div className="card" style={{ marginBottom: 20 }}>
        <div className="glow" />
        <div className="card-body">
          <div className="run-top">
            <div>
              <div className="run-state">
                <span className={`dot${active ? " pulse" : ""}${jobState === "failed" || jobState === "cancelled" ? " warn" : ""}`} />
                {stateLabel}
              </div>
              <div className="run-sub">
                {sourcePath ? basename(sourcePath) : "—"}
                {outputPath ? ` → ${outputPath}` : ""}
                {format ? ` · ${format}` : ""}
                {checkpointing
                  ? ` · ${
                      checkpointEvery !== null
                        ? t("run.checkpointOn", { n: formatNumber(checkpointEvery) })
                        : t("run.checkpointOff")
                    }`
                  : ` · ${t("run.checkpointOff")}`}
                {resumedFrom !== null && resumedFrom > 0
                  ? ` · ${t("run.resumedFrom", { n: formatNumber(resumedFrom) })}`
                  : ""}
                {active && etaSeconds !== null
                  ? ` · ${t("run.remaining", { eta: formatEta(etaSeconds) })}`
                  : ""}
              </div>
            </div>
            <div className="run-top-right">
              <div className="pct">
                {fraction !== null ? (
                  <>
                    {Math.round(fraction * 100)}
                    <small>%</small>
                  </>
                ) : (
                  <>
                    {formatNumber(records)}
                    <small> {t("common.recordsUnit")}</small>
                  </>
                )}
              </div>
              {!active && (
                <button
                  className="btn sm"
                  type="button"
                  onClick={() =>
                    resultRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" })
                  }
                >
                  {t("run.viewResult")}
                </button>
              )}
            </div>
          </div>
          <div className={`progress${indeterminate ? " indeterminate" : ""}`}>
            <i
              className="live"
              style={indeterminate ? undefined : { width: `${barWidth}%` }}
            />
          </div>
          <div className="run-stats eight">
            <div className="big-stat">
              <div className="k">{t("run.records")}</div>
              <div className="v">{formatNumber(records)}</div>
            </div>
            <div className="big-stat">
              <div className="k">{t("run.rows")}</div>
              <div className="v">{formatNumber(rows)}</div>
            </div>
            <div className="big-stat">
              <div className="k">{t("run.rejected")}</div>
              <div className="v">{formatNumber(rejected)}</div>
            </div>
            <div className="big-stat">
              <div className="k">{t("run.elapsed")}</div>
              <div className="v">{formatDuration(elapsed)}</div>
            </div>
            <div className="big-stat">
              <div className="k">{t("run.throughput")}</div>
              <div className="v" style={{ fontSize: 18 }}>
                {formatRate(throughput)}
              </div>
            </div>
            <div className="big-stat">
              <div className="k">{t("run.peak")}</div>
              <div className="v" style={{ fontSize: 18 }}>
                {peak !== null ? formatMib(peak) : "—"}
              </div>
            </div>
            <div className="big-stat">
              <div className="k">{t("run.eta")}</div>
              <div className="v" style={{ fontSize: 18 }}>
                {etaText}
              </div>
            </div>
            <div className="big-stat">
              <div className="k">{t("run.part")}</div>
              <div className="v" style={{ fontSize: 18 }}>
                {progress?.part ?? "—"}
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className="grid2b" style={{ marginBottom: 20 }}>
        <div className="card">
          <div className="glow" />
          <div className="card-head">
            <span className="t">{t("run.chartTitle")}</span>
            <span className="r">{t("run.chartMeta")}</span>
          </div>
          <div className="card-body" style={{ paddingTop: 10 }}>
            <MemoryChart
              samples={jobMem}
              peak={peak}
              live={active}
              labels={{
                peak: t("run.chartPeak"),
                now: t("run.chartNow"),
                empty: t("run.chartEmpty"),
              }}
            />
          </div>
          <div className="legend">
            <span>
              <i />
              {t("run.chartNow")} {latestMem !== null ? formatMib(latestMem) : "—"}
            </span>
            <span>
              <i className="dash" />
              {t("run.chartPeak")} <b>{peak !== null ? formatMib(peak) : "—"}</b>
            </span>
          </div>
        </div>

        <div className="card">
          <div className="glow" />
          <div className="card-head">
            <span className="t">{t("run.logTitle")}</span>
            <span className="r">{t("run.logMeta")}</span>
          </div>
          <div className="card-body" style={{ paddingTop: 12 }}>
            <div className="log log-scroll" ref={logRef}>
              {jobLogs.length === 0 ? (
                <div className="hint">{t("run.logEmpty")}</div>
              ) : (
                jobLogs.map((entry, index) => (
                  <div className="ln" key={index}>
                    <span className="ts">{formatTime(entry.ts)}</span>
                    <span className="msg">
                      {entry.code ? t(entry.code, entry.vars) : entry.line}
                    </span>
                  </div>
                ))
              )}
            </div>
            <div className="run-actions">
              <span className="hint">{t("run.stopHint")}</span>
              {active ? (
                <button
                  className="btn danger"
                  type="button"
                  disabled={jobState === "cancelling"}
                  onClick={() => void stopCurrentJob()}
                >
                  {jobState === "cancelling" ? t("run.stopping") : t("run.stop")}
                </button>
              ) : (
                <div className="toolbar">
                  <button
                    className="btn ghost sm"
                    type="button"
                    onClick={() => navigate("history")}
                  >
                    {t("run.viewHistory")}
                  </button>
                  <button
                    className="btn sm"
                    type="button"
                    onClick={() => navigate("export")}
                  >
                    {t("run.again")}
                  </button>
                  {canResume && (
                    <button
                      className="btn primary sm"
                      type="button"
                      onClick={() => {
                        const outDir = str(meta.out_dir) ?? (outputPath ? dirname(outputPath) : "");
                        setExportSettings((prev) => ({
                          ...prev,
                          outDir,
                          outputName: outputPath ? basename(outputPath) : prev.outputName,
                          checkpointEvery: checkpointEvery ?? prev.checkpointEvery,
                          resume: true,
                        }));
                        navigate("export");
                      }}
                    >
                      {t("run.resume")}
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {!active && (
        <div className="card" id="run-result" ref={resultRef}>
          <div className="glow" />
          <div className="card-body">
            {jobState === "finished" && (
              <div className="banner ok">
                <div>
                  <b>{t("run.resultOk")}</b>
                  {resultRows !== null && (
                    <span>
                      {" "}
                      · {formatNumber(resultRows)} {t("common.rowsUnit")}
                    </span>
                  )}
                  {resultElapsed !== null && <span> · {formatDuration(resultElapsed)}</span>}
                  {peak !== null && <span> · {formatMib(peak)}</span>}
                </div>
              </div>
            )}
            {jobState === "failed" && (
              <div className="banner bad">
                <div style={{ minWidth: 0 }}>
                  <b>
                    {t("run.resultFailed")}
                    {errorType ? ` · ${errorType}` : ""}
                  </b>
                  {errorMessage && <pre style={{ marginTop: 6 }}>{errorMessage}</pre>}
                </div>
              </div>
            )}
            {jobState === "cancelled" && (
              <div className="banner warn">
                <div>
                  <b>{t("run.resultCancelled")}</b>
                  <div className="hint" style={{ marginTop: 4 }}>
                    {t("run.stopHint")}
                  </div>
                </div>
              </div>
            )}
            {jobState === "interrupted" && (
              <div className="banner warn">
                <div style={{ minWidth: 0 }}>
                  <b>{t("run.resultInterrupted")}</b>
                  {errorMessage && <pre style={{ marginTop: 6 }}>{errorMessage}</pre>}
                </div>
              </div>
            )}
            <div className="kv">
              {sourcePath && (
                <>
                  <div className="k">{t("run.source")}</div>
                  <div className="v">{sourcePath}</div>
                </>
              )}
              {outputPath && (
                <>
                  <div className="k">{t("run.output")}</div>
                  <div className="v">{outputPath}</div>
                </>
              )}
              {reportPath && (
                <>
                  <div className="k">{t("run.report")}</div>
                  <div className="v">{reportPath}</div>
                </>
              )}
              {format && (
                <>
                  <div className="k">{t("run.format")}</div>
                  <div className="v">{format}</div>
                </>
              )}
              {recordsSeen !== null && (
                <>
                  <div className="k">{t("run.recordsSeen")}</div>
                  <div className="v">{formatNumber(recordsSeen)}</div>
                </>
              )}
              {rejectedPath && (
                <>
                  <div className="k">{t("run.rejectedPath")}</div>
                  <div className="v">{rejectedPath}</div>
                </>
              )}
              {partialPath && (
                <>
                  <div className="k">{t("run.partial")}</div>
                  <div className="v">{partialPath}</div>
                </>
              )}
              {errorMessage && jobState !== "failed" && jobState !== "interrupted" && (
                <>
                  <div className="k">{t("run.error")}</div>
                  <div className="v">{errorMessage}</div>
                </>
              )}
              {canResume && (
                <>
                  <div className="k">{t("run.resumeAvailable")}</div>
                  <div className="v">✓</div>
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
