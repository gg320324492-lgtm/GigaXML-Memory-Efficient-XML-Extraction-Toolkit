import { useEffect, useRef, useState } from "react";

import { useWorkbench } from "../store";

export function CopyButton({
  text,
  label,
  className = "btn sm",
}: {
  text: string;
  label?: string;
  className?: string;
}) {
  const { t } = useWorkbench();
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current);
    },
    [],
  );

  const copy = async () => {
    if (!text) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const area = document.createElement("textarea");
        area.value = text;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
      }
      setCopied(true);
      if (timer.current !== null) window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };

  return (
    <button
      type="button"
      className={className}
      title={label ?? t("common.copy")}
      onClick={() => void copy()}
      disabled={!text}
    >
      {copied ? t("common.copied") : (label ?? t("common.copy"))}
    </button>
  );
}
