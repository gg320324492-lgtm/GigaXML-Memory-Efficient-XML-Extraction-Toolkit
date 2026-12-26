import type { ConfigDraft, ConfigMapping, FieldRow, FieldType, NamespaceRow } from "./types";

let counter = 0;

export function newId(prefix: string): string {
  counter += 1;
  return `${prefix}-${Date.now().toString(36)}-${counter}`;
}

export function emptyDraft(): ConfigDraft {
  return { record: "", namespaces: [], onError: "abort", fields: [] };
}

export function newField(partial?: Partial<FieldRow>): FieldRow {
  return {
    id: newId("field"),
    name: "",
    path: "",
    type: "string",
    required: false,
    ...partial,
  };
}

export function newNamespace(partial?: Partial<NamespaceRow>): NamespaceRow {
  return { id: newId("ns"), prefix: "", uri: "", ...partial };
}

export function draftToMapping(draft: ConfigDraft): ConfigMapping {
  const fields: ConfigMapping["fields"] = {};
  for (const row of draft.fields) {
    const name = row.name.trim();
    const path = row.path.trim();
    if (!name && !path) continue;
    const definition: { path: string; type?: FieldType; required?: boolean } = { path };
    if (row.type) definition.type = row.type;
    if (row.required) definition.required = true;
    fields[name] = definition;
  }
  const mapping: ConfigMapping = { version: 1, record: draft.record.trim(), fields };
  const namespaces: Record<string, string> = {};
  for (const row of draft.namespaces) {
    const uri = row.uri.trim();
    if (uri) namespaces[row.prefix.trim()] = uri;
  }
  if (Object.keys(namespaces).length > 0) mapping.namespaces = namespaces;
  mapping.on_error = draft.onError;
  return mapping;
}

export function mappingToDraft(mapping: ConfigMapping): ConfigDraft {
  const fields: FieldRow[] = Object.entries(mapping.fields ?? {}).map(([name, definition]) => ({
    id: newId("field"),
    name,
    path: typeof definition?.path === "string" ? definition.path : "",
    type: (definition?.type as FieldType) || "string",
    required: Boolean(definition?.required),
  }));
  const namespaces: NamespaceRow[] = Object.entries(mapping.namespaces ?? {}).map(
    ([prefix, uri]) => ({
      id: newId("ns"),
      prefix,
      uri: String(uri),
    }),
  );
  return {
    record: typeof mapping.record === "string" ? mapping.record : "",
    namespaces,
    onError: mapping.on_error === "quarantine" ? "quarantine" : "abort",
    fields,
  };
}
