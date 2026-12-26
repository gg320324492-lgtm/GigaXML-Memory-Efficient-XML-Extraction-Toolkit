import { formatBytes } from "../format";
import { useWorkbench } from "../store";

export function Header() {
  const { t, lang, toggleLang, theme, toggleTheme, doc } = useWorkbench();
  return (
    <header className="top">
      <div className="brand">
        <div className="word">
          Giga<em>XML</em>
        </div>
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
        <span className="pill">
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
