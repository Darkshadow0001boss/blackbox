import React from "react";
import type { Flag, FlagSeverity } from "../types";

interface FlagBadgeProps {
  flag?: Flag;
  severity?: FlagSeverity;
  label?: string;
  count?: number;
}

export const FlagBadge: React.FC<FlagBadgeProps> = ({ flag, severity, label, count }) => {
  const sev = flag?.severity ?? severity ?? "info";
  const text = label ?? flag?.type.replace(/_/g, " ") ?? "flag";

  return (
    <span className={`flag-badge sev-${sev}`} title={flag?.title ?? text}>
      <span className="flag-icon" aria-hidden="true">
        {sev === "critical" ? "▲" : sev === "warning" ? "◆" : "●"}
      </span>
      <span>{text}</span>
      {count !== undefined && count > 1 && <span className="flag-count mono">×{count}</span>}
    </span>
  );
};
