import { Fragment, type ReactNode } from "react";

function highlightValue(value: string): ReactNode {
  if (value === "") return null;
  if (value.startsWith("'") || value.startsWith('"')) return <span className="s">{value}</span>;
  if (/^(true|false|null)$/.test(value)) return <span className="n">{value}</span>;
  if (/^-?\d+(\.\d+)?$/.test(value)) return <span className="n">{value}</span>;
  if (value.startsWith("{") || value.startsWith("[")) return <span className="p">{value}</span>;
  return <span className="s">{value}</span>;
}

function highlightLine(line: string): ReactNode {
  if (line.trimStart().startsWith("#")) return <span className="c">{line}</span>;
  const match = line.match(/^(\s*)([^:#]+?)(:)(\s*)(.*)$/);
  if (!match) return <span>{line}</span>;
  const [, indent, key, colon, space, rest] = match;
  return (
    <>
      {indent}
      <span className="k">{key}</span>
      <span className="p">{colon}</span>
      {space}
      {highlightValue(rest)}
    </>
  );
}

export function YamlCode({ text }: { text: string }) {
  if (!text) return <div className="code">—</div>;
  const lines = text.replace(/\n$/, "").split("\n");
  return (
    <div className="code">
      {lines.map((line, index) => (
        <Fragment key={index}>
          {highlightLine(line)}
          {index < lines.length - 1 ? "\n" : ""}
        </Fragment>
      ))}
    </div>
  );
}
