import { useEffect, useMemo } from "react";

import { EmptyState } from "../components/EmptyState";
import { PageHead } from "../components/PageHead";
import { draftToMapping } from "../config";
import { formatNumber } from "../format";
import { localizeSampleNote } from "../localize";
import { useWorkbench } from "../store";

export function PreviewPage() {
  const {
    t,
    page,
    doc,
    draft,
    draftValidation,
    configValid,
    configName,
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
    navigate,
  } = useWorkbench();

  const currentKey = useMemo(
    () =>
      JSON.stringify({
        source: doc?.path ?? "",
        config: draftValidation.ok ? draftToMapping(draft) : draft,
        limit: previewLimit,
      }),
    [doc?.path, draft, draftValidation, previewLimit],
  );

  useEffect(() => {
    if (page !== "preview" || !doc || !configValid || previewLoading) return;
    if (previewKey === currentKey || previewAttemptKey === currentKey) return;
    void runSample();
  }, [
    page,
    doc,
    configValid,
    previewLoading,
    previewKey,
    previewAttemptKey,
    currentKey,
    runSample,
  ]);

  if (!doc || (!configValid && draft.fields.length === 0)) {
    return (
      <section className="page active">
        <PageHead
          eyebrow={t("preview.eyebrow")}
          title={
            <>
              {t("preview.title1")}
              <em>{t("preview.titleEm")}</em>
              {t("preview.title2")}
            </>
          }
          desc={t("preview.desc")}
        />
        <EmptyState
          icon="▤"
          title={t("preview.empty")}
          sub={t("preview.emptySub")}
          action={
            <button className="btn primary" type="button" onClick={() => navigate("fields")}>
              {t("preview.goFields")}
            </button>
          }
        />
      </section>
    );
  }

  const jsonl = preview
    ? preview.rows
        .map((row) => {
          const entry: Record<string, string> = {};
          preview.headers.forEach((header, index) => {
            entry[header] = row[index] ?? "";
          });
          return JSON.stringify(entry);
        })
        .join("\n")
    : "";

  return (
    <section className="page active">
      <PageHead
        eyebrow={t("preview.eyebrow")}
        title={
          <>
            {t("preview.title1")}
            <em>{t("preview.titleEm")}</em>
            {t("preview.title2")}
          </>
        }
        desc={
          <>
            <code>
              gigaxml sample {doc.name} -c {configName || "config"}.yaml -n {previewLimit}
            </code>{" "}
            · {t("preview.desc")}
          </>
        }
        right={
          <div className="toolbar">
            <span className="hint">{t("preview.limitBefore")}</span>
            <input
              className="inp"
              style={{ width: 64 }}
              type="number"
              min={1}
              max={1000}
              value={previewLimit}
              onChange={(event) => {
                const value = Number.parseInt(event.target.value, 10);
                if (Number.isFinite(value)) {
                  setPreviewLimit(Math.min(1000, Math.max(1, value)));
                }
              }}
            />
            <span className="hint">{t("preview.limitAfter")}</span>
            <div className="seg">
              <button
                type="button"
                className={previewView === "table" ? "on" : ""}
                onClick={() => setPreviewView("table")}
              >
                {t("preview.table")}
              </button>
              <button
                type="button"
                className={previewView === "jsonl" ? "on" : ""}
                onClick={() => setPreviewView("jsonl")}
              >
                {t("preview.jsonl")}
              </button>
            </div>
            <button
              className="btn sm"
              type="button"
              disabled={previewLoading || !configValid}
              onClick={() => void runSample()}
            >
              {t("preview.resample")}
            </button>
          </div>
        }
      />

      <div className="card" style={{ marginBottom: 20 }}>
        <div className="glow" />
        <div className="card-head">
          <span className="t">{t("preview.sampleTitle")}</span>
          <span className="r">
            {preview
              ? t("preview.sampleMeta", {
                  shown: preview.rows.length,
                  total: preview.written,
                })
              : previewLoading
                ? t("preview.sampling")
                : "—"}
          </span>
        </div>
        <div className="card-body" style={{ paddingTop: 8 }}>
          {previewError && (
            <div className="banner bad">
              <pre>{previewError}</pre>
            </div>
          )}
          {previewLoading && (
            <div className="pulse-card" style={{ padding: "26px 6px" }}>
              <span className="spinner" />
              {t("preview.sampling")}
            </div>
          )}
          {!previewLoading && preview && preview.rows.length === 0 && (
            <div className="empty" style={{ padding: "26px 12px" }}>
              <div className="t">{t("preview.noRows")}</div>
              <div className="s">{t("preview.noRowsSub")}</div>
            </div>
          )}
          {!previewLoading && preview && preview.rows.length > 0 && previewView === "table" && (
            <div className="tbl-wrap">
              <table className="tbl">
                <thead>
                  <tr>
                    <th />
                    {preview.headers.map((header) => (
                      <th key={header}>{header}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.rows.map((row, rowIndex) => (
                    <tr key={rowIndex}>
                      <td className="rn">{rowIndex + 1}</td>
                      {preview.headers.map((header, cellIndex) => (
                        <td key={header}>{row[cellIndex] ?? ""}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {!previewLoading && preview && preview.rows.length > 0 && previewView === "jsonl" && (
            <pre className="code jsonl">{jsonl}</pre>
          )}
          {!previewLoading && !preview && !previewError && (
            <div className="hint" style={{ padding: "12px 4px" }}>
              {t("preview.emptySub")}
            </div>
          )}
          {preview?.note && (
            <div className="hint" style={{ marginTop: 12 }}>
              {t("preview.note")}: {localizeSampleNote(preview, t)}
            </div>
          )}
        </div>
        <div className="card-foot">
          <span>
            <span className="dot" style={{ marginRight: 6 }} />
            {preview
              ? t("preview.foot", {
                  rows: formatNumber(preview.written),
                  elapsed: (preview.elapsed_seconds ?? 0).toFixed(2),
                  rejected: formatNumber(preview.rejected),
                })
              : "—"}
          </span>
          <button className="btn primary sm" type="button" onClick={() => navigate("export")}>
            {t("preview.next")}
          </button>
        </div>
      </div>

      {preview && preview.rejected_rows.length > 0 && (
        <div className="card">
          <div className="glow" />
          <div className="card-head">
            <span className="t">{t("preview.rejectedTitle")}</span>
            <span className="r">
              {t("preview.rejectedMeta", { n: preview.rejected_rows.length })}
            </span>
          </div>
          <div className="card-body" style={{ paddingTop: 8 }}>
            <div className="tbl-wrap">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>{t("preview.colIndex")}</th>
                    <th>{t("preview.colRecordPath")}</th>
                    <th>{t("preview.colError")}</th>
                    <th>{t("preview.colField")}</th>
                    <th>{t("preview.colRaw")}</th>
                    <th>{t("preview.colMessage")}</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.rejected_rows.map((entry, index) => (
                    <tr key={index}>
                      <td className="rn">{entry.index ?? index + 1}</td>
                      <td>{entry.record_path ?? ""}</td>
                      <td>{entry.error ?? ""}</td>
                      <td>{entry.field ?? ""}</td>
                      <td>{entry.raw ?? ""}</td>
                      <td className="wrap">{entry.message ?? ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
