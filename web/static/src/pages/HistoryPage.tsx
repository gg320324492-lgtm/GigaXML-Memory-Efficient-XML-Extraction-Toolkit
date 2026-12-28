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

  const history = state?.history ?? [];
  const recent = state?.recent ?? [];
  const okCount = history.filter((entry) => entry.status === "ok").length;
  const resumableCount = history.filter((entry) => entry.can_resume).length;
  const rowsTotal = history.reduce(
    (sum, entry) => sum + (entry.rows_total ?? entry.rows ?? 0),
    0,
  );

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
            <div className="tbl-wrap" style={{ maxHeight: 520 }}>
              <div className="run-row head">
                <span>{t("history.colStatus")}</span>
                <span>{t("history.colSource")}</span>
                <span>{t("history.colOutput")}</span>
                <span>{t("history.colRows")}</span>
                <span>{t("history.colRejected")}</span>
                <span>{t("history.colElapsed")}</span>
                <span>{t("history.colPeak")}</span>
                <span>{t("history.colFinished")}</span>
                <span />
              </div>
              {history.map((entry) => {
                const status = statusInfo(entry, t);
                const rowsText = !entry.has_report
                  ? t("history.unknownNoReport")
                  : !entry.readable
                    ? t("history.unknownUnreadable")
                    : formatNumber(entry.rows_total ?? entry.rows ?? 0);
                return (
                  <div className="run-row" key={entry.directory}>
                    <span>
                      <span className={`badge ${status.cls}`}>
                        <span className={`dot${status.cls === "warn" ? " warn" : ""}`} />
                        {status.label}
                      </span>
                    </span>
                    <span className="path" title={entry.source ?? ""}>
                      {entry.source ? basename(entry.source) : "—"}
                    </span>
                    <span className="mono" title={entry.output ?? ""}>
                      {entry.output ?? "—"}
                    </span>
                    <span className="mono">{rowsText}</span>
                    <span className="mono">
                      {entry.rejected !== null ? formatNumber(entry.rejected) : "—"}
                    </span>
                    <span className="mono">
                      {entry.elapsed_seconds !== null
                        ? formatDuration(entry.elapsed_seconds)
                        : "—"}
                    </span>
                    <span className="mono">
                      {entry.peak_rss_mb !== null
                        ? formatMib(entry.peak_rss_mb)
                        : t("history.notRecorded")}
                    </span>
                    <span className="mono">
                      {formatDateTime(entry.finished_at ?? entry.started_at)}
                    </span>
                    <span className="toolbar" style={{ gap: 6 }}>
                      {entry.has_report && (
                        <span
                          className="link"
                          onClick={() => void openHistoryReport(entry.directory)}
                        >
                          {t("history.viewReport")}
                        </span>
                      )}
                      {entry.can_resume && (
                        <span
                          className="link"
                          onClick={() => void resumeFromHistory(entry)}
                        >
                          {t("history.resume")}
                        </span>
                      )}
                      <span
                        className="link"
                        style={{ color: "var(--dim)" }}
                        title={t("history.forget")}
                        onClick={() => void forgetHistoryEntry(entry.directory)}
                      >
                        ×
                      </span>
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
          <div className="modal" onClick={(event) => event.stopPropagation()}>
            <div className="toolbar" style={{ justifyContent: "space-between", marginBottom: 10 }}>
              <h3 style={{ margin: 0 }}>{t("history.reportTitle")}</h3>
              <button className="btn sm" type="button" onClick={closeHistoryReport}>
                {t("history.reportClose")}
              </button>
            </div>
            <div className="hint" style={{ marginBottom: 12 }}>
              {historyReport.report_path}
            </div>
            {historyReport.error && (
              <div className="banner bad">
                <pre>{historyReport.error}</pre>
              </div>
            )}
            <pre className="code" style={{ maxHeight: "60vh" }}>
              {historyReport.report
                ? JSON.stringify(historyReport.report, null, 2)
                : historyReport.text}
            </pre>
          </div>
        </div>
      )}
    </section>
  );
}
