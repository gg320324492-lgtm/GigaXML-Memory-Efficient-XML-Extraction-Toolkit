import { useEffect, useRef, useState } from "react";

import { PageHead } from "../components/PageHead";
import {
  basename,
  formatBytes,
  formatDateTime,
  formatDuration,
  formatMib,
  formatNumber,
} from "../format";
import type { Translate } from "../i18n";
import { middleEllipsis } from "../localize";
import { useWorkbench } from "../store";
import type { HistoryEntry } from "../types";

function statusInfo(entry: HistoryEntry, t: Translate): { label: string; cls: string } {
  if (!entry.has_report) return { label: t("history.statusStopped"), cls: "warn" };
  if (!entry.readable) return { label: t("history.statusUnreadable"), cls: "warn" };
  if (entry.status === "ok") return { label: t("history.statusOk"), cls: "acc" };
  if (entry.status === "interrupted") {
    return { label: t("history.statusInterrupted"), cls: "warn" };
  }
  return { label: entry.status ?? t("history.statusFailed"), cls: "warn" };
}

function reportValue(report: Record<string, unknown> | null, key: string): string {
  if (!report) return "—";
  const value = report[key];
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "number") return formatNumber(value);
  if (typeof value === "string") return value;
  return String(value);
}

export function HistoryPage() {
  const {
    t,
    state,
    refreshState,
    historyReport,
    historyReportError,
    openHistoryReport,
    closeHistoryReport,
    forgetHistoryEntry,
    resumeFromHistory,
    openPath,
    navigate,
  } = useWorkbench();
  const [copied, setCopied] = useState(false);
  const closeRef = useRef<HTMLButtonElement>(null);
  const triggerRef = useRef<HTMLElement | null>(null);
  const copyTimer = useRef<number | null>(null);

  useEffect(() => {
    if (!historyReport) return;
    const previous = triggerRef.current;
    closeRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeHistoryReport();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      previous?.focus?.();
    };
  }, [historyReport, closeHistoryReport]);

  useEffect(
    () => () => {
      if (copyTimer.current !== null) window.clearTimeout(copyTimer.current);
    },
    [],
  );

  const history = state?.history ?? [];
  const recent = state?.recent ?? [];
  const okCount = history.filter((entry) => entry.status === "ok").length;
  const resumableCount = history.filter((entry) => entry.can_resume).length;
  const rowsTotal = history.reduce(
    (sum, entry) => sum + (entry.rows_total ?? entry.rows ?? 0),
    0,
  );

  const openReport = (directory: string) => {
    triggerRef.current = document.activeElement as HTMLElement | null;
    void openHistoryReport(directory);
  };

  const reportText = historyReport
    ? historyReport.report
      ? JSON.stringify(historyReport.report, null, 2)
      : historyReport.text
    : "";

  const copyReport = async () => {
    if (!reportText) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(reportText);
      } else {
        const area = document.createElement("textarea");
        area.value = reportText;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
      }
      setCopied(true);
      if (copyTimer.current !== null) window.clearTimeout(copyTimer.current);
      copyTimer.current = window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };

  const downloadReport = () => {
    if (!reportText || !historyReport) return;
    const blob = new Blob([reportText], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "run-report.json";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  const report = historyReport?.report ?? null;

  return (
    <section className="page active">
      <PageHead
        eyebrow={t("history.eyebrow")}
        title={
          <>
            {t("history.title1")}
            <em>{t("history.titleEm")}</em>
            {t("history.title2")}
          </>
        }
        desc={t("history.desc")}
        right={
          <button className="btn sm" type="button" onClick={() => void refreshState()}>
            {t("history.refresh")}
          </button>
        }
      />

      <div className="hist-grid">
        <div className="big-stat">
          <div className="k">{t("history.total")}</div>
          <div className="v">{history.length}</div>
        </div>
        <div className="big-stat">
          <div className="k">{t("history.ok")}</div>
          <div className="v" style={{ color: "var(--acc)" }}>
            {okCount}
          </div>
        </div>
        <div className="big-stat">
          <div className="k">{t("history.resumable")}</div>
          <div className="v" style={{ color: "var(--warn)" }}>
            {resumableCount}
          </div>
        </div>
        <div className="big-stat">
          <div className="k">{t("history.rowsTotal")}</div>
          <div className="v">
            {formatNumber(rowsTotal)}
            <em>rows</em>
          </div>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 20 }}>
        <div className="glow" />
        <div className="card-head">
          <span className="t">{t("history.tableTitle")}</span>
          <span className="r">{t("history.tableMeta", { n: history.length })}</span>
        </div>
        <div className="card-body" style={{ paddingTop: 8 }}>
          {history.length === 0 ? (
            <div className="empty" style={{ padding: "30px 12px" }}>
              <div className="t">{t("history.empty")}</div>
              <div className="s">{t("history.emptySub")}</div>
            </div>
          ) : (
            <div className="tbl-wrap history-table" style={{ maxHeight: 520 }}>
              <div className="run-row head">
                <span>{t("history.colStatus")}</span>
                <span>{t("history.colSource")}</span>
                <span>{t("history.colOutput")}</span>
                <span>{t("history.colRows")}</span>
                <span>{t("history.colRejected")}</span>
                <span>{t("history.colElapsed")}</span>
                <span>{t("history.colPeak")}</span>
                <span>{t("history.colFinished")}</span>
                <span className="row-actions"> </span>
              </div>
              {history.map((entry) => {
                const status = statusInfo(entry, t);
                const rowsText = !entry.has_report
                  ? t("history.unknownNoReport")
                  : !entry.readable
                    ? t("history.unknownUnreadable")
                    : formatNumber(entry.rows_total ?? entry.rows ?? 0);
                const sourceName = entry.source ? basename(entry.source) : "—";
                const outputText = entry.output ? middleEllipsis(entry.output, 36) : "—";
                return (
                  <div className="run-row" key={entry.directory}>
                    <span>
                      <span className={`badge ${status.cls}`}>
                        <span className={`dot${status.cls === "warn" ? " warn" : ""}`} />
                        {status.label}
                      </span>
                    </span>
                    <span className="path ellipsis" title={entry.source ?? ""}>
                      {sourceName}
                    </span>
                    <span className="mono ellipsis" title={entry.output ?? ""}>
                      {outputText}
                    </span>
                    <span className="mono nowrap">{rowsText}</span>
                    <span className="mono nowrap">
                      {entry.rejected !== null ? formatNumber(entry.rejected) : "—"}
                    </span>
                    <span className="mono nowrap">
                      {entry.elapsed_seconds !== null
                        ? formatDuration(entry.elapsed_seconds)
                        : "—"}
                    </span>
                    <span className="mono nowrap">
                      {entry.peak_rss_mb !== null
                        ? formatMib(entry.peak_rss_mb)
                        : t("history.notRecorded")}
                    </span>
                    <span className="mono nowrap">
                      {formatDateTime(entry.finished_at ?? entry.started_at)}
                    </span>
                    <span className="toolbar row-actions" style={{ gap: 6 }}>
                      {entry.has_report && (
                        <button
                          type="button"
                          className="link"
                          onClick={() => openReport(entry.directory)}
                        >
                          {t("history.viewReport")}
                        </button>
                      )}
                      {entry.can_resume && (
                        <button
                          type="button"
                          className="link"
                          onClick={() => void resumeFromHistory(entry)}
                        >
                          {t("history.resume")}
                        </button>
                      )}
                      <button
                        type="button"
                        className="link dim-link"
                        title={t("history.forget")}
                        aria-label={t("history.forget")}
                        onClick={() => void forgetHistoryEntry(entry.directory)}
                      >
                        ×
                      </button>
                    </span>
                  </div>
                );
              })}
            </div>
          )}
          {historyReportError && (
            <div className="banner bad" style={{ marginTop: 14, marginBottom: 0 }}>
              <pre>{t("history.reportError", { msg: historyReportError })}</pre>
            </div>
          )}
        </div>
      </div>

      <div className="card">
        <div className="glow" />
        <div className="card-head">
          <span className="t">{t("history.recentTitle")}</span>
          <span className="r">RECENT · {recent.length}</span>
        </div>
        <div className="card-body" style={{ paddingTop: 12 }}>
          {recent.length === 0 ? (
            <div className="hint">{t("history.recentEmpty")}</div>
          ) : (
            <div className="rf-grid">
              {recent.map((entry) => (
                <div
                  key={entry.path}
                  className="rf"
                  style={{ opacity: entry.exists ? 1 : 0.55 }}
                  onClick={() => {
                    if (!entry.exists) return;
                    void openPath(entry.path).then((info) => {
                      if (info) navigate("open");
                    });
                  }}
                >
                  <span className="n" title={entry.path}>
                    {entry.name}
                  </span>
                  <span className="s">
                    {formatBytes(entry.size_bytes)}
                    {entry.modified ? ` · ${formatDateTime(entry.modified)}` : ""}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {historyReport && (
        <div className="modal-back" onClick={closeHistoryReport}>
          <div
            className="modal report-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="history-report-title"
            tabIndex={-1}
            onClick={(event) => event.stopPropagation()}
          >
            <div className="modal-head">
              <h3 id="history-report-title">{t("history.reportTitle")}</h3>
              <div className="toolbar">
                <button className="btn sm" type="button" onClick={() => void copyReport()}>
                  {copied ? t("history.reportCopied") : t("history.reportCopy")}
                </button>
                <button className="btn sm" type="button" onClick={downloadReport}>
                  {t("history.reportDownload")}
                </button>
                <button
                  ref={closeRef}
                  className="btn primary sm"
                  type="button"
                  onClick={closeHistoryReport}
                >
                  {t("history.reportClose")}
                </button>
              </div>
            </div>
            <div className="hint report-path" title={historyReport.report_path}>
              {historyReport.report_path}
            </div>
            {historyReport.error && (
              <div className="banner bad">
                <pre>{historyReport.error}</pre>
              </div>
            )}
            <div className="section-label">{t("history.reportSummary")}</div>
            <div className="report-summary">
              <div>
                <span>{t("history.reportStatus")}</span>
                <b>{reportValue(report, "status")}</b>
              </div>
              <div>
                <span>{t("history.reportRows")}</span>
                <b>{reportValue(report, "rows")}</b>
              </div>
              <div>
                <span>{t("history.reportRejected")}</span>
                <b>{reportValue(report, "rejected")}</b>
              </div>
              <div>
                <span>{t("history.reportElapsed")}</span>
                <b>
                  {typeof report?.elapsed_seconds === "number"
                    ? formatDuration(report.elapsed_seconds)
                    : "—"}
                </b>
              </div>
              <div>
                <span>{t("history.reportPeak")}</span>
                <b>
                  {typeof report?.peak_rss_mb === "number"
                    ? formatMib(report.peak_rss_mb)
                    : "—"}
                </b>
              </div>
              <div>
                <span>{t("history.reportFormat")}</span>
                <b>{reportValue(report, "format")}</b>
              </div>
              <div className="wide">
                <span>{t("history.reportSource")}</span>
                <b title={reportValue(report, "source")}>{reportValue(report, "source")}</b>
              </div>
              <div className="wide">
                <span>{t("history.reportOutput")}</span>
                <b title={reportValue(report, "output")}>{reportValue(report, "output")}</b>
              </div>
            </div>
            <div className="section-label">JSON</div>
            {reportText ? (
              <pre className="code report-json">{reportText}</pre>
            ) : (
              <div className="hint">{t("history.reportEmpty")}</div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
