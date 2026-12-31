import { useRef, useState, type DragEvent } from "react";

import { CopyButton } from "../components/CopyButton";
import { formatBytes, formatClock, formatDateTime, formatMib, formatNumber } from "../format";
import { useWorkbench } from "../store";

export function OpenPage() {
  const {
    t,
    doc,
    openPath,
    state,
    report,
    reportPath,
    navigate,
    loadSavedConfig,
    removeRecentEntry,
  } = useWorkbench();
  const [pathInput, setPathInput] = useState("");
  const [opening, setOpening] = useState(false);
  const [dropHint, setDropHint] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const submit = async (value?: string) => {
    const target = (value ?? pathInput).trim();
    if (!target) {
      inputRef.current?.focus();
      return;
    }
    setOpening(true);
    try {
      const info = await openPath(target);
      if (info) {
        setPathInput(info.path);
        setDropHint(false);
      }
    } finally {
      setOpening(false);
    }
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    const file = event.dataTransfer.files?.[0];
    if (!file) return;
    const maybePath = (file as File & { path?: string }).path;
    if (maybePath) {
      setPathInput(maybePath);
      void submit(maybePath);
    } else {
      setPathInput(file.name);
      setDropHint(true);
      inputRef.current?.focus();
    }
  };

  const candidateCount =
    report && doc && reportPath === doc.path ? (report.candidates[0]?.count ?? null) : null;
  const estimateSeconds = doc?.estimated_seconds ?? 0;
  const recent = state?.recent ?? [];
  const configs = state?.configs ?? [];

  return (
    <section className="page active">
      <div className="hero">
        <div className="eyebrow">{t("open.eyebrow")}</div>
        <h1>
          {t("open.title1")} <em>{t("open.titleEm")}</em>
          {t("open.title2")}
        </h1>
        <p>{t("open.desc")}</p>
      </div>
      <div className="grid2">
        <div className="card">
          <div className="glow" />
          <div className="card-body">
            <div
              className="drop"
              onDragOver={(event) => event.preventDefault()}
              onDrop={onDrop}
              onClick={() => inputRef.current?.focus()}
            >
              <div className="ico">⇩</div>
              <div className="t">{t("open.dropTitle")}</div>
              <div className="s">{t("open.dropSub")}</div>
              <div className="path-row" onClick={(event) => event.stopPropagation()}>
                <input
                  ref={inputRef}
                  className="inp"
                  value={pathInput}
                  title={pathInput}
                  placeholder={t("open.pathPlaceholder")}
                  onChange={(event) => setPathInput(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") void submit();
                  }}
                />
                <CopyButton text={pathInput} label={t("open.pathCopy")} className="btn sm" />
                <button
                  className="btn primary"
                  type="button"
                  disabled={opening}
                  onClick={() => void submit()}
                >
                  {opening ? t("open.opening") : t("open.choose")}
                </button>
              </div>
              {dropHint && <div className="hint-line">{t("open.dropHint")}</div>}
            </div>

            {doc && (
              <>
                <div className="doc-line">
                  <div className="fi">{doc.name.toLowerCase().endsWith(".gz") ? "GZ" : "XML"}</div>
                  <div style={{ minWidth: 0 }}>
                    <div className="nm">{doc.name}</div>
                    <div className="pt">{doc.path}</div>
                  </div>
                  <div className="meta">
                    <b>{formatBytes(doc.size_bytes)}</b>
                    {doc.modified ? ` · ${formatDateTime(doc.modified)}` : ""}
                    {doc.estimate_note ? (
                      <>
                        <br />
                        {doc.estimate_note}
                      </>
                    ) : null}
                  </div>
                </div>
                <div className="big-stats">
                  <div className="big-stat">
                    <div className="k">{t("open.statSize")}</div>
                    <div className="v">
                      {formatBytes(doc.size_bytes)}
                    </div>
                    <div className="s">
                      {doc.size_bytes < 1024 * 1024
                        ? t("open.statSizeSmall")
                        : formatMib(doc.size_mib)}
                    </div>
                  </div>
                  <div className="big-stat">
                    <div className="k">{t("open.statRecords")}</div>
                    <div className="v">
                      {candidateCount !== null ? formatNumber(candidateCount) : "—"}
                    </div>
                    <div className="s">
                      {candidateCount !== null
                        ? t("open.statRecordsSub")
                        : t("open.statRecordsNone")}
                    </div>
                  </div>
                  <div className="big-stat">
                    <div className="k">{t("open.statTime")}</div>
                    <div className="v">
                      {estimateSeconds >= 1 ? formatClock(estimateSeconds) : "—"}
                    </div>
                    <div className="s">
                      {estimateSeconds >= 1
                        ? t("open.statTimeSub")
                        : t("open.statTimeNone")}
                    </div>
                  </div>
                </div>
              </>
            )}

            <div className="run-actions">
              <span className="hint">{t("open.nextHint")}</span>
              <button
                className="btn primary"
                type="button"
                disabled={!doc}
                onClick={() => navigate("structure")}
              >
                {t("open.next")}
              </button>
            </div>
          </div>
        </div>

        <div className="card">
          <div className="glow" />
          <div className="card-head">
            <span className="t">{t("open.recentTitle")}</span>
            <span className="r">RECENT · {recent.length}</span>
          </div>
          <div className="card-body" style={{ paddingTop: 8 }}>
            {recent.length === 0 ? (
              <div className="hint" style={{ padding: "10px 4px" }}>
                {t("open.recentEmpty")}
              </div>
            ) : (
              <ul className="recent">
                {recent.map((entry) => (
                  <li
                    key={entry.path}
                    onClick={() => {
                      if (entry.exists) void openPath(entry.path);
                    }}
                    style={{ opacity: entry.exists ? 1 : 0.55 }}
                  >
                    <span className="fi">
                      {entry.name.toLowerCase().endsWith(".gz") ? "GZ" : "XML"}
                    </span>
                    <span className="nm" title={entry.path}>
                      {entry.name}
                    </span>
                    {!entry.exists && <span className="badge warn">{t("open.recentMissing")}</span>}
                    <span className="sz">{formatBytes(entry.size_bytes)}</span>
                    <button
                      type="button"
                      className="btn ghost sm"
                      title={t("open.remove")}
                      onClick={(event) => {
                        event.stopPropagation();
                        void removeRecentEntry(entry.path);
                      }}
                    >
                      ×
                    </button>
                    <span className="ar">→</span>
                  </li>
                ))}
              </ul>
            )}
            <div style={{ height: 1, background: "var(--line)", margin: "14px 0" }} />
            <div className="card-head" style={{ padding: "0 0 10px" }}>
              <span className="t">{t("open.configsTitle")}</span>
              <span className="r">CONFIGS</span>
            </div>
            {configs.length === 0 ? (
              <div className="hint" style={{ padding: "4px" }}>
                {t("open.configsEmpty")}
              </div>
            ) : (
              <div className="rf-grid">
                {configs.map((config) => (
                  <div
                    key={config.name}
                    className="rf"
                    onClick={() => {
                      void loadSavedConfig(config.name).then(() => navigate("fields"));
                    }}
                  >
                    <span className="n">{config.name}.yaml</span>
                    <span className="s">
                      {config.fields !== null
                        ? t("open.configFields", { n: config.fields })
                        : "!"}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
