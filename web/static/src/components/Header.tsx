import { formatBytes } from "../format";
import { Logo } from "./Logo";
import { useWorkbench } from "../store";

export function Header() {
  const { t, lang, toggleLang, theme, toggleTheme, doc } = useWorkbench();
  return (
    <header className="top">
      <div className="brand">
        <Logo />
        <div className="sub">{t("brand.sub")}</div>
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
        <span className="pill cli">
          <span className="dot pulse" />
          {t("header.cli")}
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
