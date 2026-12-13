import React from "react";
import type { StatsBucket } from "../types";
import { formatUsd } from "../lib/format";

interface SparklineProps {
  buckets: StatsBucket[];
}

export const Sparkline: React.FC<SparklineProps> = ({ buckets }) => {
  if (buckets.length === 0) {
    return <div className="empty-inline">No time-series buckets available yet.</div>;
  }

  const width = 620;
  const height = 180;
  const padL = 46;
  const padR = 12;
  const padT = 14;
  const padB = 28;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;

  const maxCost = Math.max(0.05, ...buckets.map((b) => b.total_cost_usd));
  const barSlot = innerW / buckets.length;
  const barW = Math.max(8, barSlot * 0.64);

  const yTicks = [0, 0.5, 1].map((frac) => ({
    y: padT + innerH * (1 - frac),
    val: maxCost * frac,
  }));

  return (
    <div className="sparkline-wrap">
      <svg viewBox={`0 0 ${width} ${height}`} className="sparkline-svg" role="img" aria-label="Spend versus wasted spend over time">
        {yTicks.map((t, idx) => (
          <g key={idx}>
            <line x1={padL} y1={t.y} x2={width - padR} y2={t.y} stroke="#1f2a37" strokeDasharray="3 3" />
            <text x={padL - 6} y={t.y + 4} textAnchor="end" className="chart-axis-text">
              {formatUsd(t.val)}
            </text>
          </g>
        ))}

        {buckets.map((b, idx) => {
          const x = padL + idx * barSlot + (barSlot - barW) / 2;
          const totalH = (b.total_cost_usd / maxCost) * innerH;
          const wastedH = (Math.min(b.wasted_cost_usd, b.total_cost_usd) / maxCost) * innerH;
          const goodH = Math.max(0, totalH - wastedH);
          const goodY = padT + innerH - totalH;
          const wastedY = padT + innerH - wastedH;

          return (
            <g key={idx}>
              <title>
                {`${b.label}: ${b.trace_count} run(s) — Total ${formatUsd(b.total_cost_usd)}, Wasted ${formatUsd(b.wasted_cost_usd)}`}
              </title>
              {goodH > 0 && (
                <rect x={x} y={goodY} width={barW} height={goodH} rx={2} fill="#4da3ff" fillOpacity={0.78} />
              )}
              {wastedH > 0 && (
                <rect x={x} y={wastedY} width={barW} height={wastedH} rx={2} fill="#ff4d4f" fillOpacity={0.9} />
              )}
              {totalH === 0 && (
                <rect x={x} y={padT + innerH - 2} width={barW} height={2} rx={1} fill="#1f2a37" />
              )}
              {(idx === 0 || idx === Math.floor(buckets.length / 2) || idx === buckets.length - 1) && (
                <text x={x + barW / 2} y={height - 8} textAnchor="middle" className="chart-axis-text">
                  {b.label}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <div className="chart-legend">
        <span>
          <i className="legend-dot" style={{ background: "#4da3ff" }} /> Productive spend
        </span>
        <span>
          <i className="legend-dot" style={{ background: "#ff4d4f" }} /> Wasted spend
        </span>
      </div>
    </div>
  );
};
