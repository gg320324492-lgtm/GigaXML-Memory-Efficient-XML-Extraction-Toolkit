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

function Pages() {
  const { page, loadError, t, refreshState } = useWorkbench();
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
    <AnimatePresence mode="wait">
      <motion.div
        key={page}
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -6 }}
        transition={{ duration: 0.22, ease: [0.2, 0.7, 0.2, 1] }}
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

function Toasts() {
  const { toasts } = useWorkbench();
  return (
    <div className="toast">
      <AnimatePresence>
        {toasts.map((item) => (
          <motion.div
            key={item.id}
            className={`item ${item.kind}`}
            initial={{ opacity: 0, y: 12, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.97 }}
          >
            {item.message}
          </motion.div>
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
