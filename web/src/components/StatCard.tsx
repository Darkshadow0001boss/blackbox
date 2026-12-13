import React from "react";

interface StatCardProps {
  label: string;
  value: string;
  sublabel?: string;
  tone?: "default" | "danger" | "warning" | "success" | "accent";
}

export const StatCard: React.FC<StatCardProps> = ({
  label,
  value,
  sublabel,
  tone = "default",
}) => {
  return (
    <div className={`stat-card tone-${tone}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value mono">{value}</div>
      {sublabel && <div className="stat-sublabel">{sublabel}</div>}
    </div>
  );
};
