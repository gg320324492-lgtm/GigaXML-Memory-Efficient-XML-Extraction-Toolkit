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

export type DraftIssueCode =
  | "recordRequired"
  | "fieldsRequired"
  | "fieldNameRequired"
  | "fieldPathRequired"
  | "fieldNameDuplicate"
  | "namespaceUriRequired"
  | "namespacePrefixDuplicate";

export interface DraftIssue {
  code: DraftIssueCode;
  params?: Record<string, string | number>;
}

export interface DraftFieldErrors {
  name?: DraftIssue;
  path?: DraftIssue;
}

export interface DraftNamespaceErrors {
  prefix?: DraftIssue;
  uri?: DraftIssue;
}

export interface DraftValidation {
  ok: boolean;
  issues: DraftIssue[];
  fieldErrors: Record<string, DraftFieldErrors>;
  namespaceErrors: Record<string, DraftNamespaceErrors>;
  recordIssue?: DraftIssue;
  duplicateNames: string[];
}

export class DraftValidationError extends Error {
  validation: DraftValidation;

  constructor(validation: DraftValidation) {
    super("the field table has validation errors");
    this.name = "DraftValidationError";
    this.validation = validation;
  }
}

/**
 * Validate the editable row arrays before anything is turned into a mapping.
 *
 * The row array is the source of truth. Building a `fields` object first would let a
 * duplicate name overwrite the earlier row before validation ever saw it, which is the
 * exact data-loss bug this function exists to prevent.
 */
export function validateDraft(draft: ConfigDraft): DraftValidation {
  const issues: DraftIssue[] = [];
  const fieldErrors: Record<string, DraftFieldErrors> = {};
  const namespaceErrors: Record<string, DraftNamespaceErrors> = {};
  const duplicateNames: string[] = [];

  const record = draft.record.trim();
  let recordIssue: DraftIssue | undefined;
  if (!record) {
    recordIssue = { code: "recordRequired" };
    issues.push(recordIssue);
  }

  if (draft.fields.length === 0) {
    issues.push({ code: "fieldsRequired" });
  }

  const nameRows = new Map<string, FieldRow[]>();
  for (const row of draft.fields) {
    const name = row.name.trim();
    const path = row.path.trim();
    const entry: DraftFieldErrors = {};
    if (!name) {
      entry.name = { code: "fieldNameRequired" };
    } else {
      const key = name.toLocaleLowerCase();
      const bucket = nameRows.get(key) ?? [];
      bucket.push(row);
      nameRows.set(key, bucket);
    }
    if (!path) {
      entry.path = { code: "fieldPathRequired" };
    }
    if (entry.name || entry.path) {
      fieldErrors[row.id] = entry;
    }
  }

  for (const rows of nameRows.values()) {
    if (rows.length < 2) continue;
    const name = rows[0].name.trim();
    duplicateNames.push(name);
    const indices = rows.map((row) => draft.fields.indexOf(row));
    rows.forEach((row, index) => {
      const entry = fieldErrors[row.id] ?? {};
      const otherIndex = indices.find((candidate) => candidate !== indices[index]) ?? indices[0];
      entry.name = {
        code: "fieldNameDuplicate",
        params: { name, row: indices[index] + 1, other: otherIndex + 1 },
      };
      fieldErrors[row.id] = entry;
      if (index === 0) {
        issues.push(entry.name);
      }
    });
  }

  for (const row of draft.fields) {
    const entry = fieldErrors[row.id];
    if (!entry) continue;
    if (entry.name && entry.name.code !== "fieldNameDuplicate") issues.push(entry.name);
    if (entry.path) issues.push(entry.path);
  }

  const prefixRows = new Map<string, NamespaceRow[]>();
  for (const row of draft.namespaces) {
    const prefix = row.prefix.trim();
    const uri = row.uri.trim();
    const entry: DraftNamespaceErrors = {};
    if (prefix && !uri) {
      entry.uri = { code: "namespaceUriRequired", params: { prefix } };
    }
    if (prefix) {
      const key = prefix.toLocaleLowerCase();
      const bucket = prefixRows.get(key) ?? [];
      bucket.push(row);
      prefixRows.set(key, bucket);
    }
    if (entry.uri) {
      namespaceErrors[row.id] = entry;
      issues.push(entry.uri);
    }
  }

  for (const rows of prefixRows.values()) {
    if (rows.length < 2) continue;
    const prefix = rows[0].prefix.trim();
    for (const row of rows) {
      const entry = namespaceErrors[row.id] ?? {};
      entry.prefix = { code: "namespacePrefixDuplicate", params: { prefix } };
      namespaceErrors[row.id] = entry;
    }
    issues.push({ code: "namespacePrefixDuplicate", params: { prefix } });
  }

  return {
    ok: issues.length === 0,
    issues,
    fieldErrors,
    namespaceErrors,
    recordIssue,
    duplicateNames,
  };
}

/**
 * Build the wire mapping from the row array. Throws instead of silently overwriting a
 * duplicate field: callers must run `validateDraft` first and block save/preview when it
 * fails.
 */
export function draftToMapping(draft: ConfigDraft): ConfigMapping {
  const validation = validateDraft(draft);
  if (!validation.ok) {
    throw new DraftValidationError(validation);
  }
  const fields: ConfigMapping["fields"] = {};
  for (const row of draft.fields) {
    const name = row.name.trim();
    const path = row.path.trim();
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
