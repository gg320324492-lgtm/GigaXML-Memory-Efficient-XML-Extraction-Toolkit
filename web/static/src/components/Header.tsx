import pkg from "../../package.json";
import { formatBytes } from "../format";
import { Logo } from "./Logo";
import { useWorkbench } from "../store";

export function Header() {
  const {
    t,
    lang,
    toggleLang,
    theme,
    toggleTheme,
    doc,
    state,
    jobState,
    inspectState,
    jobStarting,
  } = useWorkbench();
  const running =
    jobStarting ||
    ["starting", "running", "cancelling"].includes(jobState) ||
    ["starting", "running", "cancelling"].includes(inspectState);
  const error = !running && (jobState === "failed" || inspectState === "failed");
  const cliState = running ? "running" : error ? "error" : "ready";
  const cliLabel = t(
    cliState === "running"
      ? "header.cliRunning"
      : cliState === "error"
        ? "header.cliError"
        : "header.cliReady",
  );
  const cliTitle = t(
    cliState === "running"
      ? "header.cliTitleRunning"
      : cliState === "error"
        ? "header.cliTitleError"
        : "header.cliTitleReady",
  );
  const version = state?.version ?? pkg.version;
  return (
    <header className="top">
      <div className="brand">
        <Logo />
        <div className="sub">{t("brand.sub", { version })}</div>
      </div>
      <div className="top-right">
        <button
          className="toggle"
          type="button"
          title={t("header.langTitle")}
          onClick={toggleLang}
        >
          {lang === "zh" ? "EN" : "中"}
        </button>
        <button
          className="toggle"
          type="button"
          title={t("header.themeTitle")}
          onClick={toggleTheme}
        >
          {theme === "dark" ? "☀" : "☾"}
        </button>
        <span className="pill cli" title={cliTitle}>
          <span
            className={`dot${running ? " pulse" : ""}${error ? " bad" : ""}`}
            aria-hidden="true"
          />
          {t("header.cli")} · {cliLabel}
        </span>
        {doc && (
          <span className="pill">
            <b>{doc.name}</b> · {formatBytes(doc.size_bytes)}
          </span>
        )}
      </div>
    </header>
  );
}
