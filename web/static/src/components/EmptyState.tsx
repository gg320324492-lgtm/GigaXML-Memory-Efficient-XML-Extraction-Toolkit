import type { ReactNode } from "react";

export function EmptyState({
  icon,
  title,
  sub,
  action,
}: {
  icon: string;
  title: string;
  sub?: string;
  action?: ReactNode;
}) {
  return (
    <div className="card">
      <div className="glow" />
      <div className="empty">
        <div className="ico">{icon}</div>
        <div className="t">{title}</div>
        {sub && <div className="s">{sub}</div>}
        {action}
      </div>
    </div>
  );
}
