import { formatMib } from "../format";
import type { MemSample } from "../types";

export function MemoryChart({
  samples,
  peak,
  labels,
  live = false,
}: {
  samples: MemSample[];
  peak: number | null;
  labels: { peak: string; now: string; empty: string };
  live?: boolean;
}) {
  if (samples.length === 0) {
    return <div className="chart-empty">{labels.empty}</div>;
  }
  const width = 820;
  const height = 220;
  const padL = 46;
  const padR = 18;
  const padT = 18;
  const padB = 26;
  const maxT = Math.max(samples[samples.length - 1].t, 1);
  const observedMax = Math.max(...samples.map((sample) => sample.rss_mb), peak ?? 0, 1);
  const yMax = observedMax * 1.15;
  const x = (t: number) => padL + (t / maxT) * (width - padL - padR);
  const y = (value: number) => padT + (1 - value / yMax) * (height - padT - padB);
  const points = samples
    .map((sample) => `${x(sample.t).toFixed(1)},${y(sample.rss_mb).toFixed(1)}`)
    .join(" ");
  const area = `${padL},${height - padB} ${points} ${x(maxT).toFixed(1)},${height - padB}`;
  const latest = samples[samples.length - 1];
  const peakValue = peak ?? Math.max(...samples.map((sample) => sample.rss_mb));
  const grid = [0, 0.25, 0.5, 0.75, 1];
  return (
    <div className="chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="memory curve">
        <defs>
          <linearGradient id="memFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--chart-line-1)" stopOpacity="0.26" />
            <stop offset="100%" stopColor="var(--chart-line-1)" stopOpacity="0.02" />
          </linearGradient>
          <linearGradient id="memLine" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="var(--chart-line-1)" />
            <stop offset="100%" stopColor="var(--chart-line-3)" />
          </linearGradient>
        </defs>
        {grid.map((fraction) => {
          const gy = padT + fraction * (height - padT - padB);
          const value = yMax * (1 - fraction);
          return (
            <g key={fraction}>
              <line
                x1={padL}
                x2={width - padR}
                y1={gy}
                y2={gy}
                stroke="var(--chart-grid)"
                strokeWidth="1"
              />
              <text
                x={padL - 8}
                y={gy + 3}
                textAnchor="end"
                fontSize="11"
                fill="var(--chart-axis)"
              >
                {value.toFixed(0)}
              </text>
            </g>
          );
        })}
        <polygon className="area" points={area} fill="url(#memFill)" />
        <polyline
          className="curve"
          points={points}
          pathLength={1}
          fill="none"
          stroke="url(#memLine)"
          strokeWidth="2.2"
          strokeLinejoin="round"
          strokeLinecap="round"
        />
        <line
          x1={padL}
          x2={width - padR}
          y1={y(peakValue)}
          y2={y(peakValue)}
          stroke="var(--chart-baseline)"
          strokeWidth="1"
          strokeDasharray="4 4"
        />
        <text
          x={width - padR}
          y={Math.max(12, y(peakValue) - 5)}
          textAnchor="end"
          fontSize="11"
          fill="var(--chart-label)"
        >
          {labels.peak} {formatMib(peakValue)}
        </text>
        <circle
          className={`chart-dot${live ? " live" : ""}`}
          cx={x(latest.t)}
          cy={y(latest.rss_mb)}
          r="3.5"
          fill="var(--chart-dot)"
        />
        <text x={padL} y={height - 8} fontSize="11" fill="var(--chart-axis)">
          0s
        </text>
        <text x={width - padR} y={height - 8} textAnchor="end" fontSize="11" fill="var(--chart-axis)">
          {maxT.toFixed(1)}s
        </text>
      </svg>
    </div>
  );
}
