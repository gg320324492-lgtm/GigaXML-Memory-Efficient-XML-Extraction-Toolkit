import { Fragment, useEffect, useState } from "react";

import { CopyButton } from "../components/CopyButton";
import { EmptyState } from "../components/EmptyState";
import { PageHead } from "../components/PageHead";
import { formatBytes, formatMib, formatNumber } from "../format";
import { localizeEvidence } from "../localize";
import { useWorkbench } from "../store";
import type { Candidate } from "../types";

function ScoreRing({ score }: { score: number }) {
  const radius = 18;
  const circumference = 2 * Math.PI * radius;
  const clamped = Math.min(1, Math.max(0, score));
  const offset = circumference * (1 - clamped);
  return (
    <div className="ring">
      <svg viewBox="0 0 44 44">
        <circle cx="22" cy="22" r={radius} fill="none" stroke="var(--ring-track)" strokeWidth="3" />
        <circle
          cx="22"
          cy="22"
          r={radius}
          fill="none"
          stroke="url(#ringGrad)"
          strokeWidth="3"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
        />
        <defs>
          <linearGradient id="ringGrad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="var(--chart-line-1)" />
            <stop offset="100%" stopColor="var(--chart-line-3)" />
          </linearGradient>
        </defs>
      </svg>
      <span>{score.toFixed(2)}</span>
    </div>
  );
}

function candidateSub(candidate: Candidate): string {
  const attributes = candidate.attribute_names.length ? candidate.attribute_names.join(", ") : "—";
  const children = candidate.child_tags.length ? candidate.child_tags.join(", ") : "—";
  return `${attributes} · ${children}`;
}

export function StructurePage() {
  const {
    t,
    page,
    doc,
    report,
    reportPath,
    inspectState,
    inspectLogs,
    inspectError,
    selectedCandidate,
    setSelectedCandidate,
    runInspect,
    stopInspect,
    generateFromCandidate,
    navigate,
  } = useWorkbench();

  const inspecting = ["starting", "running", "cancelling"].includes(inspectState);
  const [inferTypes, setInferTypes] = useState(false);

  useEffect(() => {
    if (page !== "structure" || !doc) return;
    if (report && reportPath === doc.path) return;
    if (inspectState !== "idle") return;
    void runInspect();
  }, [page, doc, report, reportPath, inspectState, runInspect]);

  if (!doc) {
    return (
      <section className="page active">
        <PageHead
          eyebrow={t("structure.eyebrow")}
          title={
            <>
              {t("structure.title1")}
              <em>{t("structure.titleEm")}</em>
              {t("structure.title2")}
            </>
          }
          desc={t("structure.desc")}
        />
        <EmptyState
          icon="⇩"
          title={t("structure.noDoc")}
          sub={t("structure.noDocSub")}
          action={
            <button className="btn primary" type="button" onClick={() => navigate("open")}>
              {t("structure.goOpen")}
            </button>
          }
        />
      </section>
    );
  }

  const selected = report?.candidates[selectedCandidate] ?? report?.candidates[0] ?? null;
  const selectedFields = selected
    ? selected.attribute_names.length + selected.child_tags.length
    : 0;
  const missingNsCount = report
    ? report.candidates.filter((candidate) => candidate.missing_namespaces.length > 0).length
    : 0;
  const evidenceText = selected ? localizeEvidence(selected, t) : "";

  return (
    <section className="page active">
      <PageHead
        eyebrow={t("structure.eyebrow")}
        title={
          <>
            {t("structure.title1")}
            <em>{t("structure.titleEm")}</em>
            {t("structure.title2")}
          </>
        }
        desc={
          <>
            <code>gigaxml inspect {doc.name} --json</code> · {t("structure.desc")}
          </>
        }
        right={
          <button
            className="btn sm"
            type="button"
            disabled={inspecting}
            onClick={() => void runInspect()}
          >
            {t("structure.reanalyze")}
          </button>
        }
      />

      {inspecting && (
        <div className="card" style={{ marginBottom: 20 }}>
          <div className="glow" />
          <div className="pulse-card">
            <span className="spinner" />
            <div style={{ flex: 1 }}>
              <div style={{ color: "var(--ink)", fontWeight: 550 }}>{t("structure.analyzing")}</div>
              <div className="hint" style={{ marginTop: 3 }}>
                {t("structure.analyzingSub")}
              </div>
            </div>
            <button
              className="btn danger sm"
              type="button"
              disabled={inspectState === "cancelling"}
              onClick={() => void stopInspect()}
            >
              {t("structure.cancel")}
            </button>
          </div>
          {inspectLogs.length > 0 && (
            <div className="card-body" style={{ paddingTop: 0 }}>
              <div className="log">
                {inspectLogs.map((line, index) => (
                  <div className="ln" key={index}>
                    <span className="msg">{line}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {inspectError && !inspecting && (
        <div className="banner bad">
          <pre>{inspectError}</pre>
        </div>
      )}

      {report && (
        <>
          <div className="chips">
            <div className="chip">
              <span className="k">{t("structure.chipElements")}</span>
              <span className="v">{formatNumber(report.elements_seen)}</span>
            </div>
            <div className="chip">
              <span className="k">{t("structure.chipDepth")}</span>
              <span className="v">
                {report.depth.seen} <em>/ {report.depth.limit}</em>
              </span>
            </div>
            <div className="chip">
              <span className="k">{t("structure.chipPaths")}</span>
              <span className="v">
                {formatNumber(report.path_table.tracked)}{" "}
                <em>/ {formatNumber(report.path_table.limit)}</em>
              </span>
            </div>
            <div className="chip">
              <span className="k">{t("structure.chipNamespaces")}</span>
              <span className="v">{Object.keys(report.namespaces).length}</span>
            </div>
            <div className="chip">
              <span className="k">{t("structure.chipInput")}</span>
              <span className="v">
                {report.input_mb !== null ? formatMib(report.input_mb) : "—"}
              </span>
            </div>
          </div>

          {(report.shadowed_prefixes.length > 0 ||
            report.unmapped_namespaces.length > 0 ||
            report.path_table.truncated ||
            report.depth.truncated ||
            missingNsCount > 0) && (
            <div className="banner warn">
              <div>
                {report.shadowed_prefixes.length > 0 && (
                  <div>
                    {t("structure.warnShadowed", { list: report.shadowed_prefixes.join(", ") })}
                  </div>
                )}
                {report.unmapped_namespaces.length > 0 && (
                  <div>
                    {t("structure.warnUnmapped", { list: report.unmapped_namespaces.join(", ") })}
                  </div>
                )}
                {report.path_table.truncated && (
                  <div>
                    {t("structure.warnPathsTruncated", {
                      n: formatNumber(report.path_table.untracked_occurrences),
                    })}
                  </div>
                )}
                {report.depth.truncated && <div>{t("structure.warnDepthTruncated")}</div>}
                {missingNsCount > 0 && (
                  <div>{t("structure.warnMissingNs", { n: missingNsCount })}</div>
                )}
              </div>
            </div>
          )}

          <div className="card" style={{ marginBottom: 20 }}>
            <div className="glow" />
            <div className="card-head">
              <span className="t">{t("structure.candidatesTitle")}</span>
              <span className="r">
                {t("structure.candidatesMeta", { n: report.candidates.length })}
              </span>
            </div>
            <div className="card-body" style={{ paddingTop: 10 }}>
              {report.candidates.length === 0 ? (
                <div className="empty" style={{ padding: "26px 12px" }}>
                  <div className="t">{t("structure.noCandidates")}</div>
                  <div className="s">{t("structure.noCandidatesSub")}</div>
                </div>
              ) : (
                report.candidates.map((candidate, index) => {
                  const nestedIndex = candidate.nested_inside
                    ? report.candidates.findIndex((item) => item.path === candidate.nested_inside) + 1
                    : 0;
                  const isSelected = index === selectedCandidate;
                  return (
                    <div
                      key={candidate.path}
                      className={`cand${isSelected ? " sel" : ""}`}
                      onClick={() => setSelectedCandidate(index)}
                    >
                      <div className="rank">{index + 1}</div>
                      <div className="main">
                        <div className={`path${nestedIndex ? " nested" : ""}`}>
                          {nestedIndex ? "↳ " : ""}
                          {candidate.path}{" "}
                          {index === 0 && !nestedIndex && (
                            <span className="badge acc">{t("structure.recommended")}</span>
                          )}
                          {nestedIndex > 0 && (
                            <span className="badge">
                              {t("structure.nestedIn", { n: nestedIndex })}
                            </span>
                          )}
                          {candidate.child_tags.length === 0 && (
                            <span className="badge">{t("structure.leaf")}</span>
                          )}
                          {candidate.missing_namespaces.length > 0 && (
                            <span className="badge warn">
                              {candidate.missing_namespaces.join(", ")}
                            </span>
                          )}
                        </div>
                        <div className="sub" title={localizeEvidence(candidate, t)}>
                          {candidateSub(candidate)}
                        </div>
                      </div>
                      <div className="right">
                        <div className="count">
                          <div className="n">{formatNumber(candidate.count)}</div>
                          <div className="l">{t("structure.occurrences")}</div>
                        </div>
                        <ScoreRing score={candidate.score} />
                      </div>
                    </div>
                  );
                })
              )}
            </div>
            {selected && (
              <div className="card-foot">
                <span>
                  {t("structure.selected")} <b>{selected.path}</b>{" "}
                  {t("structure.selectedMeta", {
                    count: formatNumber(selected.count),
                    fields: selectedFields,
                  })}
                </span>
                <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
                  <label className="chk" title={t("structure.inferTypesHint")}>
                    <input
                      type="checkbox"
                      checked={inferTypes}
                      onChange={(event) => setInferTypes(event.target.checked)}
                    />
                    {t("structure.inferTypes")}
                  </label>
                  <button
                    className="btn primary"
                    type="button"
                    onClick={() =>
                      void generateFromCandidate(selected, {
                        inferTypes,
                        source: doc.path,
                        paths: report?.paths,
                      })
                    }
                  >
                    {t("structure.generate")}
                  </button>
                </div>
              </div>
            )}
          </div>

          <div className="grid2b">
            <div className="card">
              <div className="glow" />
              <div className="card-head">
                <span className="t">{t("structure.pathsTitle")}</span>
                <span className="r">
                  {t("structure.pathsMeta", { n: formatNumber(report.paths.length) })}
                </span>
              </div>
              <div className="card-body" style={{ paddingTop: 8 }}>
                <div className="tbl-wrap" style={{ maxHeight: 360 }}>
                  <table className="tbl">
                    <thead>
                      <tr>
                        <th style={{ textAlign: "right" }}>{t("structure.colCount")}</th>
                        <th style={{ textAlign: "right" }}>{t("structure.colDepth")}</th>
                        <th style={{ textAlign: "right" }}>{t("structure.colKids")}</th>
                        <th>{t("structure.colPath")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {report.paths.slice(0, 200).map((entry) => (
                        <tr key={entry.path}>
                          <td className="num">{formatNumber(entry.count)}</td>
                          <td className="mut" style={{ textAlign: "right" }}>
                            {entry.depth}
                          </td>
                          <td className="mut" style={{ textAlign: "right" }}>
                            {entry.child_tags.length}
                          </td>
                          <td className="wrap-any">{entry.path}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div className="card">
              <div className="glow" />
              <div className="card-head">
                <span className="t">{t("structure.namespacesTitle")}</span>
                <span className="r">{Object.keys(report.namespaces).length}</span>
              </div>
              <div className="card-body" style={{ paddingTop: 10 }}>
                {Object.keys(report.namespaces).length === 0 ? (
                  <div className="hint">{t("structure.namespacesEmpty")}</div>
                ) : (
                  <div className="kv">
                    {Object.entries(report.namespaces).map(([prefix, uri]) => (
                      <Fragment key={prefix}>
                        <div className="k">{prefix || "<default>"}</div>
                        <div className="v">{uri}</div>
                      </Fragment>
                    ))}
                  </div>
                )}
                <div className="section-label">{t("structure.evidence")}</div>
                {selected ? (
                  <>
                    <div className="hint evidence-text" style={{ lineHeight: 1.7 }}>
                      {evidenceText}
                    </div>
                    <div style={{ marginTop: 8 }}>
                      <CopyButton text={evidenceText} className="btn ghost sm" />
                    </div>
                  </>
                ) : (
                  <div className="hint">—</div>
                )}
                <div className="hint" style={{ marginTop: 12 }}>
                  {formatBytes(doc.size_bytes)} · {doc.path}
                </div>
              </div>
            </div>
          </div>
        </>
      )}
    </section>
  );
}
