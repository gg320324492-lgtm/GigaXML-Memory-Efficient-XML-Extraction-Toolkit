import { PAGE_ORDER, useWorkbench, type Page } from "../store";

const LABEL_KEYS: Record<Page, string> = {
  open: "nav.open",
  structure: "nav.structure",
  fields: "nav.fields",
  preview: "nav.preview",
  export: "nav.export",
  run: "nav.run",
  history: "nav.history",
};

export function Steps() {
  const { t, page, navigate } = useWorkbench();
  const currentIndex = PAGE_ORDER.indexOf(page);
  return (
    <nav className="steps" aria-label="steps">
      {PAGE_ORDER.map((step, index) => {
        const active = page === step;
        const done = currentIndex >= 0 && index < currentIndex;
        return (
          <button
            key={step}
            type="button"
            className={`step${active ? " active" : ""}${done ? " done" : ""}`}
            onClick={() => navigate(step)}
          >
            <span className="n">{String(index + 1).padStart(2, "0")}</span>
            {t(LABEL_KEYS[step])}
          </button>
        );
      })}
      <button
        type="button"
        className={`step hist${page === "history" ? " active" : ""}`}
        onClick={() => navigate("history")}
      >
        <span className="n">◷</span>
        {t("nav.history")}
      </button>
    </nav>
  );
}
