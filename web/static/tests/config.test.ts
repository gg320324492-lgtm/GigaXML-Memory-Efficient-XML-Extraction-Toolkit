import assert from "node:assert/strict";
import test from "node:test";

import {
  DraftValidationError,
  draftToMapping,
  emptyDraft,
  mappingToDraft,
  newField,
  newNamespace,
  validateDraft,
} from "../src/config.ts";
import { localizeBackendMessage, localizeEvidence, middleEllipsis } from "../src/localize.ts";
import { STRINGS, translate } from "../src/i18n.ts";

test("duplicate field names are reported on every row and never silently overwrite", () => {
  const draft = {
    ...emptyDraft(),
    record: "/catalog/product",
    fields: [
      newField({ name: "id", path: "@id" }),
      newField({ name: " id ", path: "@sku" }),
    ],
  };
  const validation = validateDraft(draft);
  assert.equal(validation.ok, false);
  assert.deepEqual(validation.duplicateNames, ["id"]);
  for (const row of draft.fields) {
    assert.equal(validation.fieldErrors[row.id]?.name?.code, "fieldNameDuplicate");
    assert.equal(validation.fieldErrors[row.id]?.name?.params?.name, "id");
  }
  assert.equal(validation.fieldErrors[draft.fields[0].id]?.name?.params?.other, 2);
  assert.equal(validation.fieldErrors[draft.fields[1].id]?.name?.params?.other, 1);
  assert.equal(validation.issues.filter((i) => i.code === "fieldNameDuplicate").length, 1);
  assert.throws(() => draftToMapping(draft), (error: unknown) => {
    assert.ok(error instanceof DraftValidationError);
    assert.equal(error.validation.ok, false);
    return true;
  });
});

test("empty field name, empty path, empty record and empty field list are invalid", () => {
  const draft = {
    ...emptyDraft(),
    record: "  ",
    fields: [newField({ name: " ", path: "" })],
  };
  const validation = validateDraft(draft);
  assert.equal(validation.ok, false);
  assert.equal(validation.recordIssue?.code, "recordRequired");
  const row = draft.fields[0];
  assert.equal(validation.fieldErrors[row.id]?.name?.code, "fieldNameRequired");
  assert.equal(validation.fieldErrors[row.id]?.path?.code, "fieldPathRequired");
  assert.equal(validateDraft(emptyDraft()).issues.some((i) => i.code === "fieldsRequired"), true);
  assert.equal(
    validateDraft(emptyDraft()).issues.some((i) => i.code === "recordRequired"),
    true,
  );
});

test("namespaces must pair prefix with URI and reject duplicate prefixes", () => {
  const draft = {
    ...emptyDraft(),
    record: "/catalog/product",
    fields: [newField({ name: "id", path: "@id" })],
    namespaces: [
      newNamespace({ prefix: "g", uri: "" }),
      newNamespace({ prefix: "G", uri: "urn:one" }),
      newNamespace({ prefix: "", uri: "urn:default" }),
    ],
  };
  const validation = validateDraft(draft);
  assert.equal(validation.ok, false);
  const [first, second, third] = draft.namespaces;
  assert.equal(validation.namespaceErrors[first.id]?.uri?.code, "namespaceUriRequired");
  assert.equal(validation.namespaceErrors[first.id]?.prefix?.code, "namespacePrefixDuplicate");
  assert.equal(validation.namespaceErrors[second.id]?.prefix?.code, "namespacePrefixDuplicate");
  assert.equal(validation.namespaceErrors[third.id], undefined);
  assert.equal(validation.issues.filter((i) => i.code === "namespacePrefixDuplicate").length, 1);
});

test("valid drafts map to YAML config and round-trip through mappingToDraft", () => {
  const draft = {
    ...emptyDraft(),
    record: "/catalog/product",
    fields: [
      newField({ name: "id", path: "@id", required: true }),
      newField({ name: "price", path: "price/text()", type: "decimal" }),
    ],
    namespaces: [newNamespace({ prefix: "g", uri: "urn:g" })],
    onError: "quarantine" as const,
  };
  assert.equal(validateDraft(draft).ok, true);
  const mapping = draftToMapping(draft);
  assert.deepEqual(Object.keys(mapping.fields), ["id", "price"]);
  assert.equal(mapping.fields.id.required, true);
  assert.equal(mapping.fields.price.type, "decimal");
  assert.deepEqual(mapping.namespaces, { g: "urn:g" });
  assert.equal(mapping.on_error, "quarantine");
  const restored = mappingToDraft(mapping);
  assert.equal(restored.record, draft.record);
  assert.deepEqual(
    restored.fields.map((row) => [row.name, row.path, row.type, row.required]),
    [
      ["id", "@id", "string", true],
      ["price", "price/text()", "decimal", false],
    ],
  );
  assert.deepEqual(restored.namespaces.map((row) => [row.prefix, row.uri]), [["g", "urn:g"]]);
});

test("all UI strings have both languages and brand subtitle is version-templated", () => {
  for (const [key, entry] of Object.entries(STRINGS)) {
    assert.ok(entry.zh.length > 0, `missing zh for ${key}`);
    assert.ok(entry.en.length > 0, `missing en for ${key}`);
  }
  assert.equal(STRINGS["brand.sub"].zh, "Web Workbench · {version}");
  assert.equal(translate("zh", "brand.sub", { version: "2.1.0" }), "Web Workbench · 2.1.0");
  assert.equal(translate("en", "brand.sub", { version: "2.1.0" }), "Web Workbench · 2.1.0");
});

test("backend errors and evidence are localized for the active language", () => {
  assert.equal(localizeBackendMessage("file not found: C:\\a.xml", "zh"), "找不到文件：C:\\a.xml");
  assert.equal(localizeBackendMessage("file not found: C:\\a.xml", "en"), "File not found: C:\\a.xml");
  assert.equal(localizeBackendMessage("a document path is required", "zh"), "请填写文档路径");
  assert.equal(
    localizeBackendMessage("not a directory: C:\\out", "zh"),
    "不是目录：C:\\out",
  );
  const xmlError = localizeBackendMessage(
    "error: Extra content at the end of the document, line 1, column 20 (file:/C:/a.xml, line 1)",
    "zh",
  );
  assert.match(xmlError, /^XML 解析失败：文档末尾有多余内容/);
  assert.match(xmlError, /第 1 行，第 20 列/);
  assert.match(xmlError, /第 1 行/);
  assert.equal(
    localizeBackendMessage("error: mismatched tag, line 2, column 3", "en"),
    "error: mismatched tag, line 2, column 3",
  );
  const evidence = localizeEvidence(
    {
      path: "/a",
      count: 12,
      depth: 2,
      attribute_names: [],
      child_tags: [],
      shape_consistency: 0.912,
      repeat_score: 0.5,
      missing_namespaces: [],
    } as never,
    (key, params) => translate("zh", key, params),
  );
  assert.match(evidence, /12 次出现/);
  assert.match(evidence, /91\.2%/);
  assert.equal(middleEllipsis("C:\\very\\long\\path\\to\\some\\output\\file.csv", 20).includes("…"), true);
});
