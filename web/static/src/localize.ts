import type { DraftIssue, DraftValidation } from "./config";
import type { Translate } from "./i18n";
import type { Candidate, Lang, SampleResult } from "./types";

export function draftIssueText(t: Translate, issue: DraftIssue): string {
  return t(`fields.err.${issue.code}`, issue.params);
}

export function draftSummaryText(t: Translate, validation: DraftValidation): string {
  return t("fields.err.summary", { n: validation.issues.length });
}


const XML_ERROR_LABELS: Record<string, string> = {
  "Extra content at the end of the document": "文档末尾有多余内容",
  "no element found": "未找到任何元素",
  "mismatched tag": "标签不匹配",
  "syntax error": "XML 语法错误",
  "unclosed token": "未闭合的标记",
  "unclosed CDATA section": "未闭合的 CDATA 段",
  "Start tag expected, '<' not found": "期望起始标签，但未找到 '<'",
};

function localizeXmlDetail(detail: string, lang: Lang): string {
  if (lang !== "zh") return detail;
  return detail
    .replace(/,?\s*line (\d+), column (\d+)/gi, "（第 $1 行，第 $2 列）")
    .replace(/\(file:([^,)]+), line (\d+)\)/g, "（文件：$1，第 $2 行）");
}

function bilingual(lang: Lang, zh: string, en: string): string {
  return lang === "zh" ? zh : en;
}

/**
 * Backend messages are stable English contract strings. Map the known ones into the
 * interface language and leave genuinely unknown prose intact rather than hiding it.
 */
export function localizeBackendMessage(message: string, lang: Lang): string {
  const text = message.trim();
  const rules: Array<[RegExp, (m: RegExpMatchArray) => string]> = [
    [
      /^file not found:\s*(.+)$/i,
      (m) => bilingual(lang, `找不到文件：${m[1]}`, `File not found: ${m[1]}`),
    ],
    [/^not a file:\s*(.+)$/i, (m) => bilingual(lang, `不是文件：${m[1]}`, `Not a file: ${m[1]}`)],
    [
      /^not a directory:\s*(.+)$/i,
      (m) => bilingual(lang, `不是目录：${m[1]}`, `Not a directory: ${m[1]}`),
    ],
    [
      /^a document path is required$/i,
      () => bilingual(lang, "请填写文档路径", "A document path is required"),
    ],
    [
      /^only \.xml and \.xml\.gz files can be opened$/i,
      () => bilingual(lang, "只能打开 .xml 或 .xml.gz 文件", "Only .xml and .xml.gz files can be opened"),
    ],
    [
      /^an output directory is required$/i,
      () => bilingual(lang, "请填写输出目录", "An output directory is required"),
    ],
    [
      /^cannot create the output directory\s*(.+?):\s*(.+)$/i,
      (m) =>
        bilingual(
          lang,
          `无法创建输出目录 ${m[1]}：${m[2]}`,
          `Cannot create the output directory ${m[1]}: ${m[2]}`,
        ),
    ],
    [
      /^output_name must be a plain file name, not a path$/i,
      () =>
        bilingual(
          lang,
          "输出文件名只能是文件名，不能包含路径",
          "Output name must be a plain file name, not a path",
        ),
    ],
    [
      /^output_name must be a string$/i,
      () => bilingual(lang, "输出文件名必须是文本", "Output name must be a string"),
    ],
    [
      /^output_name\s+(.+?)\s+conflicts with the run's own\s+(.+?);\s*choose a different output name$/i,
      (m) =>
        bilingual(
          lang,
          `输出文件名 ${m[1]} 与本次运行自身生成的 ${m[2]} 冲突，请换一个名称`,
          `Output name ${m[1]} conflicts with the run's own ${m[2]}; choose a different output name`,
        ),
    ],
    [
      /^field '([^']*)' in <config> must set 'path' to a non-empty string$/i,
      (m) =>
        bilingual(
          lang,
          `字段 “${m[1] || "（空）"}” 的路径不能为空`,
          `Field "${m[1] || "(empty)"}" must set a non-empty path`,
        ),
    ],
    [
      /^field '([^']*)' in <config> declares unsupported type '([^']*)'/i,
      (m) =>
        bilingual(
          lang,
          `字段 “${m[1]}” 的类型 “${m[2]}” 不受支持`,
          `Field "${m[1]}" declares unsupported type "${m[2]}"`,
        ),
    ],
    [
      /^field '([^']*)' in <config> must set 'required' to true or false/i,
      (m) =>
        bilingual(
          lang,
          `字段 “${m[1]}” 的必填项必须是 true 或 false`,
          `Field "${m[1]}" must set required to true or false`,
        ),
    ],
    [
      /^field name '([^']*)' in <config> must be a non-empty string$/i,
      (m) =>
        bilingual(
          lang,
          `字段名 “${m[1]}” 不能为空`,
          `Field name "${m[1]}" must be a non-empty string`,
        ),
    ],
    [
      /^<config> must set 'record' to a non-empty element path string/i,
      () =>
        bilingual(
          lang,
          "请填写记录路径（非空的元素路径）",
          "The record path must be a non-empty element path",
        ),
    ],
    [
      /^'fields' in <config> is empty; nothing would be extracted$/i,
      () =>
        bilingual(
          lang,
          "至少需要一个字段，否则不会提取任何内容",
          "At least one field is required; nothing would be extracted",
        ),
    ],
    [
      /^<config> must define 'fields'$/i,
      () => bilingual(lang, "配置必须包含字段", "The config must define fields"),
    ],
    [
      /^'fields' in <config> must be a mapping of field name to definition/i,
      () =>
        bilingual(
          lang,
          "字段列表格式无效：应为字段名到定义的映射",
          "The fields block must map field names to definitions",
        ),
    ],
    [
      /^'namespaces' in <config> must be a mapping of prefix to URI/i,
      () =>
        bilingual(
          lang,
          "命名空间格式无效：应为前缀到 URI 的映射",
          "The namespaces block must map prefixes to URIs",
        ),
    ],
    [
      /^namespace prefix '([^']*)' in <config> must map to a non-empty URI/i,
      (m) =>
        bilingual(
          lang,
          `命名空间前缀 “${m[1]}” 的 URI 不能为空`,
          `Namespace prefix "${m[1]}" must map to a non-empty URI`,
        ),
    ],
    [
      /^namespace prefix '([^']*)' in <config> must be a string$/i,
      (m) =>
        bilingual(
          lang,
          `命名空间前缀 “${m[1]}” 必须是文本`,
          `Namespace prefix "${m[1]}" must be a string`,
        ),
    ],
    [
      /^config is empty$/i,
      () => bilingual(lang, "配置为空", "The config is empty"),
    ],
    [
      /^invalid YAML:\s*(.+)$/is,
      (m) => bilingual(lang, `YAML 格式无效：${m[1]}`, `Invalid YAML: ${m[1]}`),
    ],
    [
      /^<config> must contain a mapping at the top level/i,
      () =>
        bilingual(
          lang,
          "配置顶层必须是一个映射（键值对）",
          "The config must contain a mapping at the top level",
        ),
    ],
    [
      /^field path\b.*empty segment/i,
      () => bilingual(lang, "字段路径包含空段，请检查双斜杠或末尾斜杠", "Field path contains an empty segment"),
    ],
    [
      /^record path\b.*empty segment/i,
      () => bilingual(lang, "记录路径包含空段，请检查双斜杠或末尾斜杠", "Record path contains an empty segment"),
    ],
    [
      /^no saved config named\s+(.+)$/i,
      (m) => bilingual(lang, `找不到已保存的配置：${m[1]}`, `No saved config named ${m[1]}`),
    ],
    [
      /^that config name cannot be used as a file name$/i,
      () => bilingual(lang, "这个配置名不能用作文件名", "That config name cannot be used as a file name"),
    ],
    [
      /^job not found$/i,
      () => bilingual(lang, "找不到该任务", "Job not found"),
    ],
    [
      /^not found$/i,
      () => bilingual(lang, "未找到", "Not found"),
    ],
    [
      /^method not allowed$/i,
      () => bilingual(lang, "不支持该请求方法", "Method not allowed"),
    ],
    [
      /^a history directory is required$/i,
      () => bilingual(lang, "缺少历史目录参数", "A history directory is required"),
    ],
    [
      /^that directory is not in the run history$/i,
      () => bilingual(lang, "该目录不在运行历史中", "That directory is not in the run history"),
    ],
    [
      /^there is no run report in that directory$/i,
      () => bilingual(lang, "该目录中没有运行报告", "There is no run report in that directory"),
    ],
    [
      /^the config for that run is not available$/i,
      () => bilingual(lang, "该次运行的配置已不可用", "The config for that run is not available"),
    ],
    [
      /^the report is not valid JSON:\s*(.+)$/is,
      (m) => bilingual(lang, `报告不是有效的 JSON：${m[1]}`, `The report is not valid JSON: ${m[1]}`),
    ],
    [
      /^the report is not a JSON object$/i,
      () => bilingual(lang, "报告不是 JSON 对象", "The report is not a JSON object"),
    ],
    [
      /^could not read\s+(.+?):\s*(.+)$/i,
      (m) => bilingual(lang, `无法读取 ${m[1]}：${m[2]}`, `Could not read ${m[1]}: ${m[2]}`),
    ],
    [
      /^(?:error:\s*)?(Extra content at the end of the document|no element found|mismatched tag|syntax error|unclosed token|unclosed CDATA section|Start tag expected, '<' not found)(.*)$/is,
      (m) =>
        bilingual(
          lang,
          `XML 解析失败：${XML_ERROR_LABELS[m[1]] ?? m[1]}${localizeXmlDetail(m[2], lang)}`,
          `error: ${m[1]}${m[2]}`,
        ),
    ],
    [
      /^connection lost$/i,
      () => bilingual(lang, "与后台的连接中断", "Connection lost"),
    ],
    [
      /^network error$/i,
      () => bilingual(lang, "网络错误", "Network error"),
    ],
    [
      /^HTTP (\d+)$/i,
      (m) => bilingual(lang, `请求失败（HTTP ${m[1]}）`, `Request failed (HTTP ${m[1]})`),
    ],
  ];
  for (const [pattern, render] of rules) {
    const match = text.match(pattern);
    if (match) return render(match);
  }
  return text;
}

export function localizeSampleNote(sample: SampleResult, t: Translate): string {
  if (!sample.note) return "";
  const parts: string[] = [];
  if (sample.document_exhausted && sample.written < sample.requested) {
    parts.push(
      t("preview.noteExhausted", {
        written: sample.written,
        requested: sample.requested,
      }),
    );
  } else {
    parts.push(t("preview.noteSlice", { written: sample.written }));
  }
  if (sample.rejected > 0) {
    parts.push(t("preview.noteRejected", { rejected: sample.rejected }));
  }
  return parts.join(" ");
}

export function localizeEvidence(candidate: Candidate, t: Translate): string {
  return t("structure.evidenceText", {
    count: candidate.count.toLocaleString("en-US"),
    consistency: `${(candidate.shape_consistency * 100).toFixed(1)}%`,
    repeat: candidate.repeat_score.toFixed(3),
  });
}

export function middleEllipsis(value: string, max = 44): string {
  if (value.length <= max) return value;
  const keep = Math.max(6, Math.floor((max - 1) / 2));
  return `${value.slice(0, keep)}…${value.slice(-keep)}`;
}
