import { EmptyState } from "../components/EmptyState";
import { PageHead } from "../components/PageHead";
import { YamlCode } from "../components/YamlCode";
import { newField, newNamespace } from "../config";
import { useWorkbench } from "../store";
import { FIELD_TYPES, type FieldRow, type FieldType } from "../types";

export function FieldsPage() {
  const {
    t,
    doc,
    draft,
    setDraft,
    configName,
    setConfigName,
    configYaml,
    configError,
    configValid,
    state,
    loadSavedConfig,
    saveCurrentConfig,
    deleteSavedConfig,
    navigate,
  } = useWorkbench();

  if (!doc && draft.fields.length === 0) {
    return (
      <section className="page active">
        <PageHead
          eyebrow={t("fields.eyebrow")}
          title={
            <>
              {t("fields.title1")}
              <em>{t("fields.titleEm")}</em>
              {t("fields.title2")}
            </>
          }
          desc={t("fields.desc")}
        />
        <EmptyState
          icon="⌗"
          title={t("fields.noDoc")}
          sub={t("fields.noDocSub")}
          action={
            <button className="btn primary" type="button" onClick={() => navigate("structure")}>
              {t("fields.goStructure")}
            </button>
          }
        />
      </section>
    );
  }

  const updateField = (id: string, changes: Partial<FieldRow>) => {
    setDraft((prev) => ({
      ...prev,
      fields: prev.fields.map((row) => (row.id === id ? { ...row, ...changes } : row)),
    }));
  };

  const removeField = (id: string) => {
    setDraft((prev) => ({ ...prev, fields: prev.fields.filter((row) => row.id !== id) }));
  };

  const addField = () => {
    setDraft((prev) => ({ ...prev, fields: [...prev.fields, newField()] }));
  };

  const updateNamespace = (id: string, changes: { prefix?: string; uri?: string }) => {
    setDraft((prev) => ({
      ...prev,
      namespaces: prev.namespaces.map((row) => (row.id === id ? { ...row, ...changes } : row)),
    }));
  };

  const removeNamespace = (id: string) => {
    setDraft((prev) => ({
      ...prev,
      namespaces: prev.namespaces.filter((row) => row.id !== id),
    }));
  };

  const addNamespace = () => {
    setDraft((prev) => ({ ...prev, namespaces: [...prev.namespaces, newNamespace()] }));
  };

  const savedConfigs = state?.configs ?? [];

  return (
    <section className="page active">
      <PageHead
        eyebrow={t("fields.eyebrow")}
        title={
          <>
            {t("fields.title1")}
            <em>{t("fields.titleEm")}</em>
            {t("fields.title2")}
          </>
        }
        desc={t("fields.desc")}
        right={
          <span className="pill">
            {t("fields.recordPill")} <b>{draft.record || "—"}</b>
          </span>
        }
      />
      <div className="grid2b">
        <div className="card">
          <div className="glow" />
          <div className="card-head">
            <span className="t">{t("fields.tableTitle")}</span>
            <span className="r">{t("fields.tableMeta", { n: draft.fields.length })}</span>
          </div>
          <div className="card-body" style={{ paddingTop: 10 }}>
            <div className="section-label" style={{ marginTop: 0 }}>
              {t("fields.recordLabel")}
            </div>
            <input
              className="inp"
              value={draft.record}
              placeholder="/catalog/products/product"
              onChange={(event) =>
                setDraft((prev) => ({ ...prev, record: event.target.value }))
              }
            />

            <div className="frow head" style={{ marginTop: 16 }}>
              <span>{t("fields.colName")}</span>
              <span>{t("fields.colPath")}</span>
              <span>{t("fields.colType")}</span>
              <span>{t("fields.colRequired")}</span>
              <span />
            </div>
            {draft.fields.map((row) => (
              <div className="frow" key={row.id}>
                <input
                  className="inp"
                  value={row.name}
                  placeholder="id"
                  onChange={(event) => updateField(row.id, { name: event.target.value })}
                />
                <input
                  className="inp"
                  value={row.path}
                  placeholder="@id"
                  onChange={(event) => updateField(row.id, { path: event.target.value })}
                />
                <select
                  className="inp"
                  value={row.type}
                  onChange={(event) =>
                    updateField(row.id, { type: event.target.value as FieldType })
                  }
                >
                  {FIELD_TYPES.map((type) => (
                    <option key={type} value={type}>
                      {type}
                    </option>
                  ))}
                </select>
                <label className="chk">
                  <input
                    type="checkbox"
                    checked={row.required}
                    onChange={(event) =>
                      updateField(row.id, { required: event.target.checked })
                    }
                  />
                  {row.required ? t("fields.yes") : t("fields.no")}
                </label>
                <span className="x" onClick={() => removeField(row.id)}>
                  ×
                </span>
              </div>
            ))}
            <div className="run-actions">
              <button className="btn sm" type="button" onClick={addField}>
                {t("fields.add")}
              </button>
              <span className="hint">{t("fields.hint")}</span>
            </div>

            <div className="section-label">{t("fields.namespacesLabel")}</div>
            {draft.namespaces.map((row) => (
              <div className="ns-row" key={row.id}>
                <input
                  className="inp"
                  value={row.prefix}
                  placeholder={t("fields.prefix")}
                  onChange={(event) => updateNamespace(row.id, { prefix: event.target.value })}
                />
                <input
                  className="inp"
                  value={row.uri}
                  placeholder={t("fields.uri")}
                  onChange={(event) => updateNamespace(row.id, { uri: event.target.value })}
                />
                <span className="x" onClick={() => removeNamespace(row.id)}>
                  ×
                </span>
              </div>
            ))}
            <div className="run-actions">
              <button className="btn sm" type="button" onClick={addNamespace}>
                {t("fields.addNamespace")}
              </button>
              <span className="hint">{t("fields.namespacesHint")}</span>
            </div>

            <div className="section-label">{t("fields.onErrorLabel")}</div>
            <select
              className="inp"
              value={draft.onError}
              onChange={(event) =>
                setDraft((prev) => ({
                  ...prev,
                  onError: event.target.value === "quarantine" ? "quarantine" : "abort",
                }))
              }
            >
              <option value="abort">{t("fields.onErrorAbort")}</option>
              <option value="quarantine">{t("fields.onErrorQuarantine")}</option>
            </select>
          </div>
        </div>

        <div className="card">
          <div className="glow" />
          <div className="card-head">
            <span className="t">{t("fields.previewTitle")}</span>
            <span className="r">{configName ? `${configName}.yaml` : "—"}</span>
          </div>
          <div className="card-body" style={{ paddingTop: 12 }}>
            <div className="section-label" style={{ marginTop: 0 }}>
              {t("fields.configName")}
            </div>
            <input
              className="inp"
              value={configName}
              placeholder="catalog-2026"
              onChange={(event) => setConfigName(event.target.value)}
            />
            {configError ? (
              <div className="banner bad" style={{ marginBottom: 0 }}>
                <pre>{t("fields.invalid", { msg: configError })}</pre>
              </div>
            ) : (
              <YamlCode text={configYaml} />
            )}
            {configValid && !configError && (
              <div className="hint" style={{ marginTop: 8, color: "var(--acc)" }}>
                ✓ {t("fields.valid")}
              </div>
            )}
            <div className="run-actions">
              <span className="hint">{t("fields.saveHint")}</span>
              <div className="toolbar">
                <button
                  className="btn sm"
                  type="button"
                  onClick={() => void saveCurrentConfig()}
                >
                  {t("fields.save")}
                </button>
                <button
                  className="btn primary"
                  type="button"
                  disabled={!configValid}
                  onClick={() => {
                    void saveCurrentConfig().then((ok) => {
                      if (ok) navigate("preview");
                    });
                  }}
                >
                  {t("fields.saveAndPreview")}
                </button>
              </div>
            </div>

            <div className="section-label">{t("fields.savedList")}</div>
            {savedConfigs.length === 0 ? (
              <div className="hint">{t("open.configsEmpty")}</div>
            ) : (
              <div className="saved-list">
                {savedConfigs.map((config) => (
                  <span
                    key={config.name}
                    className={`saved-chip${config.name === configName ? " on" : ""}`}
                    onClick={() => void loadSavedConfig(config.name)}
                  >
                    {config.name}
                    <span
                      className="del"
                      onClick={(event) => {
                        event.stopPropagation();
                        void deleteSavedConfig(config.name);
                      }}
                    >
                      ×
                    </span>
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
