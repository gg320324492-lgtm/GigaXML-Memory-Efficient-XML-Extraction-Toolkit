import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";

import { Header } from "./components/Header";
import { Steps } from "./components/Steps";
import { ExportPage } from "./pages/ExportPage";
import { FieldsPage } from "./pages/FieldsPage";
import { HistoryPage } from "./pages/HistoryPage";
import { OpenPage } from "./pages/OpenPage";
import { PreviewPage } from "./pages/PreviewPage";
import { RunPage } from "./pages/RunPage";
import { StructurePage } from "./pages/StructurePage";
import { useWorkbench, WorkbenchProvider } from "./store";

function TokenGate() {
  const { t } = useWorkbench();
  return (
    <div className="shell">
      <div className="card" style={{ maxWidth: 560, margin: "80px auto" }}>
        <div className="glow" />
        <div className="empty">
          <div className="ico">⚿</div>
          <div className="t">{t("common.tokenTitle")}</div>
          <div className="s">{t("common.tokenSub")}</div>
        </div>
      </div>
    </div>
  );
}

const FLOW = ["open", "structure", "fields", "preview", "export", "run", "history"];

const pageVariants = {
  enter: (direction: number) => ({
    opacity: 0,
    x: direction * 18,
    y: 6,
    filter: "blur(5px)",
  }),
  center: { opacity: 1, x: 0, y: 0, filter: "blur(0px)" },
  exit: (direction: number) => ({
    opacity: 0,
    x: direction * -12,
    y: -4,
    filter: "blur(3px)",
  }),
};

function Pages() {
  const { page, loadError, t, refreshState } = useWorkbench();
  const previous = useRef(page);
  const direction = FLOW.indexOf(page) >= FLOW.indexOf(previous.current) ? 1 : -1;

  useEffect(() => {
    previous.current = page;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    window.scrollTo({ top: 0, behavior: reduced ? "auto" : "smooth" });
  }, [page]);

  if (loadError) {
    return (
      <div className="card" style={{ maxWidth: 560, margin: "40px auto" }}>
        <div className="glow" />
        <div className="empty">
          <div className="ico">!</div>
          <div className="t">{loadError}</div>
          <button className="btn primary" type="button" onClick={() => void refreshState()}>
            {t("common.retry")}
          </button>
        </div>
      </div>
    );
  }
  return (
    <AnimatePresence mode="wait" custom={direction}>
      <motion.div
        key={page}
        custom={direction}
        variants={pageVariants}
        initial="enter"
        animate="center"
        exit="exit"
        transition={{ duration: 0.28, ease: [0.2, 0.7, 0.2, 1] }}
      >
        {page === "open" && <OpenPage />}
        {page === "structure" && <StructurePage />}
        {page === "fields" && <FieldsPage />}
        {page === "preview" && <PreviewPage />}
        {page === "export" && <ExportPage />}
        {page === "run" && <RunPage />}
        {page === "history" && <HistoryPage />}
      </motion.div>
    </AnimatePresence>
  );
}

function ToastItem({
  item,
  onDismiss,
}: {
  item: { id: string; message: string; kind: "ok" | "bad" };
  onDismiss: (id: string) => void;
}) {
  const { t } = useWorkbench();
  const [paused, setPaused] = useState(false);
  const remaining = useRef(4200);
  const started = useRef(Date.now());

  useEffect(() => {
    if (paused) return;
    started.current = Date.now();
    const timer = window.setTimeout(() => onDismiss(item.id), remaining.current);
    return () => {
      window.clearTimeout(timer);
      remaining.current = Math.max(0, remaining.current - (Date.now() - started.current));
    };
  }, [paused, item.id, onDismiss]);

  return (
    <motion.div
      className={`item ${item.kind}`}
      initial={{ opacity: 0, y: 12, scale: 0.97 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: 8, scale: 0.97 }}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      role={item.kind === "bad" ? "alert" : "status"}
    >
      <span className="toast-text">{item.message}</span>
      <button
        type="button"
        className="toast-close"
        aria-label={t("common.close")}
        title={t("common.close")}
        onClick={() => onDismiss(item.id)}
      >
        ×
      </button>
    </motion.div>
  );
}

function Toasts() {
  const { toasts, dismissToast } = useWorkbench();
  return (
    <div className="toast">
      <AnimatePresence>
        {toasts.map((item) => (
          <ToastItem key={item.id} item={item} onDismiss={dismissToast} />
        ))}
      </AnimatePresence>
    </div>
  );
}

function Shell() {
  const { token, authError } = useWorkbench();
  if (!token || authError) return <TokenGate />;
  return (
    <div className="shell">
      <Header />
      <Steps />
      <Pages />
      <Toasts />
    </div>
  );
}

export default function App() {
  return (
    <WorkbenchProvider>
      <Shell />
    </WorkbenchProvider>
  );
}
