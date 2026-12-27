import { motion, useReducedMotion } from "motion/react";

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

const SPRING = { type: "spring" as const, stiffness: 520, damping: 38, mass: 0.7 };

export function Steps() {
  const { t, page, navigate } = useWorkbench();
  const reduce = useReducedMotion();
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
            aria-current={active ? "step" : undefined}
            className={`step${active ? " active" : ""}${done ? " done" : ""}`}
            onClick={() => navigate(step)}
          >
            {active && (
              <motion.span
                layoutId="step-pill"
                className="step-pill"
                transition={reduce ? { duration: 0 } : SPRING}
              />
            )}
            <span className="n">{String(index + 1).padStart(2, "0")}</span>
            {t(LABEL_KEYS[step])}
          </button>
        );
      })}
      <button
        type="button"
        aria-current={page === "history" ? "step" : undefined}
        className={`step hist${page === "history" ? " active" : ""}`}
        onClick={() => navigate("history")}
      >
        {page === "history" && (
          <motion.span
            layoutId="step-pill"
            className="step-pill hist"
            transition={reduce ? { duration: 0 } : SPRING}
          />
        )}
        <span className="n">◷</span>
        {t("nav.history")}
      </button>
    </nav>
  );
}
