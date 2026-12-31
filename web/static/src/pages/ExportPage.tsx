import { useMemo, useRef, useState } from "react";

import { CopyButton } from "../components/CopyButton";
import { EmptyState } from "../components/EmptyState";
import { PageHead } from "../components/PageHead";
import { documentStem, formatDuration, formatNumber, formatRate } from "../format";
import { useWorkbench } from "../store";
import { FORMATS, type OutputFormat } from "../types";

const FORMAT_LABEL: Record<OutputFormat, string> = {
  csv: "CSV",
  jsonl: "JSONL",
  parquet: "PARQUET",
};

const FORMAT_DESC: Record<OutputFormat, string> = {
  csv: "export.fmtCsv",
  jsonl: "export.fmtJsonl",
  parquet: "export.fmtParquet",
};

export function ExportPage() {
  const {
    t,
    doc,
    draft,
    setDraft,
    configValid,
    configName,
    report,
    reportPath,
    selectedCandidate,
    exportSettings,
    setExportSettings,
    startRun,
    jobStarting,
    state,
    navigate,
  } = useWorkbench();
  const [outDirError, setOutDirError] = useState<string | null>(null);
  const outDirRef = useRef<HTMLTextAreaElement>(null);

  const lastRate = useMemo(() => {
    const history = state?.history ?? [];
    for (const entry of history) {
      if (entry.rows && entry.rows > 0 && entry.elapsed_seconds && entry.elapsed_seconds > 0) {
        return entry.rows / entry.elapsed_seconds;
      }
    }
    return null;
  }, [state?.history]);

  if (!doc || (!configValid && draft.fields.length === 0)) {
    return (
      <section className="page active">
        <PageHead
          eyebrow={t("export.eyebrow")}
          title={
            <>
              {t("export.title1")}
              <em>{t("export.titleEm")}</em>
              {t("export.title2")}
            </>
          }
          desc={t("export.desc")}
        />
        <EmptyState
          icon="⇥"
          title={t("export.empty")}
          sub={t("export.emptySub")}
          action={
            <button className="btn primary" type="button" onClick={() => navigate("fields")}>
              {t("export.goFields")}
            </button>
          }
        />
      </section>
    );
  }

  const checkpointing = exportSettings.checkpointEvery !== null;
  const autoName = checkpointing
    ? documentStem(doc.name)
    : `${documentStem(doc.name)}.${exportSettings.format}`;
  const candidateCount =
    report && reportPath === doc.path
      ? (report.candidates[selectedCandidate]?.count ?? null)
      : null;
  const estimatedSeconds =
    candidateCount !== null && lastRate !== null && lastRate > 0
      ? candidateCount / lastRate
      : null;

  const submitRun = () => {
    if (!exportSettings.outDir.trim()) {
      setOutDirError(t("export.outDirRequired"));
      outDirRef.current?.focus();
      outDirRef.current?.scrollIntoView?.({ block: "center", behavior: "smooth" });
      return;
    }
    setOutDirError(null);
    void startRun();
  };

  return (
    <section className="page active">
      <PageHead
        eyebrow={t("export.eyebrow")}
        title={
          <>
            {t("export.title1")}
            <em>{t("export.titleEm")}</em>
            {t("export.title2")}
          </>
        }
        desc={t("export.desc")}
        right={
          <span className="pill">
            {t("export.configPill")} <b>{configName || "config"}.yaml</b>
          </span>
        }
      />
      <div className="grid2">
        <div className="card">
          <div className="glow" />
          <div className="card-head">
            <span className="t">{t("export.optionsTitle")}</span>
            <span className="r">{t("export.optionsMeta")}</span>
          </div>
          <div className="card-body">
            <div className="form">
              <div className="form-field">
                <label htmlFor="export-out-dir">{t("export.outDir")}</label>
                <div>
                  <div className="path-edit">
                    <textarea
                      id="export-out-dir"
                      ref={outDirRef}
                      className={`inp path-input${outDirError ? " error" : ""}`}
                      rows={2}
                      value={exportSettings.outDir}
                      title={exportSettings.outDir}
                      placeholder={t("export.outDirPlaceholder")}
                      aria-invalid={Boolean(outDirError)}
                      aria-describedby={outDirError ? "export-out-dir-error" : undefined}
                      onChange={(event) => {
                        setOutDirError(null);
                        setExportSettings((prev) => ({ ...prev, outDir: event.target.value }));
                      }}
                    />
                    <CopyButton
                      text={exportSettings.outDir}
                      label={t("export.outDirCopy")}
                      className="btn sm"
                    />
                  </div>
                  {outDirError && (
                    <div id="export-out-dir-error" className="field-error" role="alert">
                      {outDirError}
                    </div>
                  )}
                </div>
              </div>
              <label>{t("export.outputName")}</label>
              <div>
                <input
                  className="inp"
                  value={exportSettings.outputName}
                  placeholder={autoName}
                  onChange={(event) =>
                    setExportSettings((prev) => ({ ...prev, outputName: event.target.value }))
                  }
                />
                <div className="hint" style={{ marginTop: 5 }}>
                  {t("export.outputNameHint", { name: autoName })}
                </div>
              </div>
              <label>{t("export.format")}</label>
              <div className="fmt-cards">
                {FORMATS.map((format) => (
                  <div
                    key={format}
                    className={`fmt${exportSettings.format === format ? " on" : ""}`}
                    onClick={() =>
                      setExportSettings((prev) => ({ ...prev, format }))
                    }
                  >
                    <div className="ft">{FORMAT_LABEL[format]}</div>
                    <div className="fs">{t(FORMAT_DESC[format])}</div>
                  </div>
                ))}
              </div>
              <label>{t("export.batchSize")}</label>
              <input
                className="inp"
                style={{ width: 140 }}
                type="number"
                min={1}
                value={exportSettings.batchSize}
                onChange={(event) => {
                  const value = Number.parseInt(event.target.value, 10);
                  if (Number.isFinite(value)) {
                    setExportSettings((prev) => ({
                      ...prev,
                      batchSize: Math.max(1, value),
                    }));
                  }
                }}
              />
              <label>{t("export.onError")}</label>
              <div className="seg">
                <button
                  type="button"
                  className={draft.onError === "quarantine" ? "on" : ""}
                  onClick={() =>
                    setDraft((prev) => ({ ...prev, onError: "quarantine" }))
                  }
                >
                  quarantine
                </button>
                <button
                  type="button"
                  className={draft.onError === "abort" ? "on" : ""}
                  onClick={() => setDraft((prev) => ({ ...prev, onError: "abort" }))}
                >
                  abort
                </button>
              </div>
              <label>{t("export.checkpoint")}</label>
              <div>
                <div className="toolbar">
                  <label className="chk">
                    <input
                      type="checkbox"
                      checked={checkpointing}
                      onChange={(event) => {
                        if (event.target.checked) {
                          setExportSettings((prev) => ({
                            ...prev,
                            checkpointEvery: prev.checkpointEvery ?? 100000,
                          }));
                        } else {
                          setExportSettings((prev) => ({
                            ...prev,
                            checkpointEvery: null,
                            resume: false,
                          }));
                        }
                      }}
                    />
                    {t("export.checkpointEvery")}
                  </label>
                  <input
                    className="inp"
                    style={{ width: 130 }}
                    type="number"
                    min={1}
                    disabled={!checkpointing}
                    value={exportSettings.checkpointEvery ?? ""}
                    onChange={(event) => {
                      const value = Number.parseInt(event.target.value, 10);
                      setExportSettings((prev) => ({
                        ...prev,
                        checkpointEvery:
                          Number.isFinite(value) && value > 0 ? value : null,
                        resume: Number.isFinite(value) && value > 0 ? prev.resume : false,
                      }));
                    }}
                  />
                </div>
                <div className="toolbar" style={{ marginTop: 8 }}>
                  <label className="chk">
                    <input
                      type="checkbox"
                      checked={exportSettings.resume && checkpointing}
                      disabled={!checkpointing}
                      onChange={(event) =>
                        setExportSettings((prev) => ({
                          ...prev,
                          resume: event.target.checked,
                        }))
                      }
                    />
                    {t("export.resume")}
                  </label>
                </div>
                <div className="hint" style={{ marginTop: 6 }}>
                  {t("export.resumeHint")}
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="card">
          <div className="glow" />
          <div className="card-head">
            <span className="t">{t("export.estimateTitle")}</span>
            <span className="r">{t("export.estimateMeta")}</span>
          </div>
          <div className="card-body">
            <div className="est">
              <div className="big-stat">
                <div className="k">{t("export.estRecords")}</div>
                <div className="v">
                  {candidateCount !== null ? formatNumber(candidateCount) : "—"}
                </div>
              </div>
              <div className="big-stat">
                <div className="k">{t("export.estTime")}</div>
                <div className="v">
                  {estimatedSeconds !== null ? formatDuration(estimatedSeconds) : "—"}
                </div>
                <div className="s">
                  {estimatedSeconds !== null && lastRate !== null
                    ? t("export.estTimeSub", { rate: formatRate(lastRate) })
                    : t("export.estTimeNone")}
                </div>
              </div>
              <div className="big-stat">
                <div className="k">{t("export.estCheckpoint")}</div>
                <div className="v" style={{ fontSize: 18 }}>
                  {checkpointing
                    ? t("export.estCheckpointOn", {
                        n: formatNumber(exportSettings.checkpointEvery ?? 0),
                      })
                    : t("export.estCheckpointOff")}
                </div>
              </div>
            </div>

            <div className="section-label">{t("export.summaryTitle")}</div>
            <div className="kv">
              <div className="k">{t("export.summaryRecord")}</div>
              <div className="v">{draft.record || "—"}</div>
              <div className="k">{t("export.summaryFields")}</div>
              <div className="v">{draft.fields.length}</div>
              <div className="k">{t("export.summaryOnError")}</div>
              <div className="v">{draft.onError}</div>
              <div className="k">{t("export.summaryFormat")}</div>
              <div className="v">{exportSettings.format}</div>
            </div>

            <div className="run-actions">
              <span className="hint">{t("export.hint")}</span>
              <button
                className="btn primary"
                type="button"
                disabled={jobStarting || !configValid}
                onClick={submitRun}
              >
                {jobStarting ? t("export.starting") : t("export.start")}
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
