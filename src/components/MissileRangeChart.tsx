import {
  ComposedChart, Area, Line, XAxis, YAxis, CartesianGrid, type DotProps,
} from "recharts";
import { useMemo } from "react";
import { useTheme } from "@/hooks/useTheme";
import { FONTS, type Theme } from "@/theme";
import { usePinnedChart } from "@/components/usePinnedChart";
import { chartAnchor } from "@/utils/chartAnchor";
import type { TooltipDescriptor } from "@/components/TooltipTable";
import { chartColors } from "@/chartColors";
import type { MissileSeries, MissilePoint } from "@/data/missiles";
import { fmtAsOf, fmtValue } from "./missileFormat";

const MONTHS = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// Bound → dot shape. This is what keeps "up to 500" and "more than 400" from
// reading as the same point: ▽ = ceiling, △ = floor, ■ = exact, ○ = planned,
// ◇ = derived-by-us, ● = approx/range (range also gets a vertical band).
export function BoundDot(props: DotProps & { payload?: MissilePoint; color: string }) {
  const { cx, cy, payload, color } = props;
  // cy is NaN when a value has no position on the axis (e.g. a 0 on a log
  // scale) — drop the dot rather than emitting <rect y="NaN">. The `== null`
  // checks also narrow the optional cx/cy to number for the paths below.
  if (cx == null || cy == null || !Number.isFinite(cx) || !Number.isFinite(cy) || !payload) return null;
  const r = 4;
  switch (payload.bound) {
    case "up_to":
      return <path d={`M${cx - r},${cy - r} L${cx + r},${cy - r} L${cx},${cy + r} Z`} fill={color} />;
    case "at_least":
      return <path d={`M${cx - r},${cy + r} L${cx + r},${cy + r} L${cx},${cy - r} Z`} fill={color} />;
    case "exact":
      return <rect x={cx - r} y={cy - r} width={2 * r} height={2 * r} fill={color} />;
    case "planned":
      return <circle cx={cx} cy={cy} r={r} fill="none" stroke={color} strokeWidth={1.6} />;
    case "derived":
      // Hollow diamond — ours, not a source figure.
      return <path d={`M${cx},${cy - r - 0.5} L${cx + r + 0.5},${cy} L${cx},${cy + r + 0.5} L${cx - r - 0.5},${cy} Z`} fill="none" stroke={color} strokeWidth={1.6} />;
    case "suspended":
      // ✕ — a stated production halt (0). On a log axis the caller pins cy to
      // the floor, so the mark still lands on the chart.
      return (
        <path
          d={`M${cx - r},${cy - r} L${cx + r},${cy + r} M${cx + r},${cy - r} L${cx - r},${cy + r}`}
          stroke={color} strokeWidth={1.8} strokeLinecap="round"
        />
      );
    default:
      return <circle cx={cx} cy={cy} r={r - 0.5} fill={color} />;
  }
}

// A disclosure is prose plus one figure, not a table of series, so this goes
// through the descriptor's `content` hatch — the quoted wording and its source
// are the substance here, and the number alone would lose them.
function describeDisclosure(p: MissilePoint, t: Theme, unit: string): TooltipDescriptor {
  return {
    header: fmtAsOf(p),
    rows: [],
    minWidth: 180,
    content: (
      <>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 12, color: t.text }}>
          <span>{fmtValue(p)}</span><span style={{ color: t.textMuted }}>{unit}</span>
        </div>
        <div style={{ color: t.textMuted, marginTop: 4, fontSize: "0.917em" }}>“{p.raw_label}”</div>
        <div style={{ color: t.textFaint, marginTop: 2, fontSize: "0.833em" }}>
          {p.org} · disclosed {p.reported_at}
        </div>
      </>
    ),
  };
}

interface Props {
  series: MissileSeries;
  unit: string;
  timeDomain: [number, number];
  ticks: number[];
  // Shared y-max across the grid (for cross-panel comparison). When omitted the
  // panel fits its own data.
  yMax?: number;
  // Per-type category swatch shown next to the title, matching the checkbox
  // list and the bars view so the colour is consistent across all three.
  swatch?: string;
}

export function MissileRangeChart({ series, unit, timeDomain, ticks, yMax, swatch }: Props) {
  const { theme: t } = useTheme();
  const c = chartColors(t);
  const color = series.combined ? c.trend : c.line;

  const ownMax = useMemo(
    () => Math.ceil(Math.max(1, ...series.points.map((p) => p.high)) * 1.15),
    [series.points],
  );
  const domainMax = yMax ?? ownMax;
  const single = series.points.length < 2;

  // The type's name: the same in every view, which is fine — the view is in
  // the URL (missiles-view=) and only one is on screen.
  const anchor = chartAnchor(series.label);
  const pin = usePinnedChart({
    chartId: `missile-range-${series.label}`,
    title: series.label,
    data: series.points,
    // Numeric epoch x-axis rather than a category — the pin keys on the raw
    // timestamp, which is what the axis dataKey yields.
    xOf: (p) => p.t,
    describe: (p) => describeDisclosure(p, t, unit),
    formatLabel: (p) => fmtAsOf(p),
    cursor: { stroke: t.textMuted, strokeWidth: 1 },
  });

  return (
    <div className="daily-card chart-card" id={anchor || undefined} {...pin.cardProps} style={{
      background: t.surface, border: `1px solid ${t.surfaceBorder}`, borderRadius: 8,
      padding: "18px 16px 12px", animation: "fadeIn 0.3s ease both",
      boxShadow: "0 1px 4px rgba(0,0,0,0.06)",
    }}>
      <div style={{
        display: "flex", alignItems: "center", gap: 8,
        fontFamily: FONTS.display, fontWeight: 700, fontSize: 12, color: t.textMuted,
        letterSpacing: "0.07em", textTransform: "uppercase", marginBottom: 2,
      }}>
        {swatch && (
          <span style={{
            width: 14, height: 14, borderRadius: 2, flexShrink: 0,
            background: swatch, border: `1px solid ${swatch}`,
          }} />
        )}
        {anchor ? <a href={`#${anchor}`} className="chart-anchor" style={{ color: "inherit", textDecoration: "none" }} title="Link to this chart">{series.label}</a> : series.label}
      </div>
      <div style={{ fontFamily: FONTS.mono, fontSize: 10, color: t.textFaint, marginBottom: 8 }}>
        {series.combined ? "reported combined · " : ""}{series.points.length} report{series.points.length === 1 ? "" : "s"}
      </div>
      <ComposedChart responsive style={{ width: "100%", height: 200 }} data={series.points} margin={{ top: 8, right: 12, left: -8, bottom: 0 }} {...pin.chartProps}>
        <CartesianGrid strokeDasharray="2 4" stroke={t.chartGrid} />
        <XAxis
          type="number" dataKey="t" scale="time" domain={timeDomain} ticks={ticks}
          tick={{ fontSize: 10, fill: t.textMuted, fontFamily: FONTS.mono }}
          tickLine={false} axisLine={false}
          tickFormatter={(v: number) => {
            const d = new Date(v);
            return `${MONTHS[d.getUTCMonth() + 1]} '${String(d.getUTCFullYear()).slice(2)}`;
          }}
        />
        <YAxis
          tick={{ fontSize: 10, fill: t.textMuted, fontFamily: FONTS.mono }}
          tickLine={false} axisLine={false}
          domain={[0, domainMax]} allowDecimals={false}
        />
        {pin.tooltip}
        {/* Range band — only visibly tall where a report gave a low–high range. */}
        <Area type="linear" dataKey="range" stroke="none" fill={color} fillOpacity={0.18} isAnimationActive={false} />
        {/* Central line through the points; gaps between reports are real time
            spans, never zero-fills. A lone point shows as just its dot. */}
        <Line
          type="linear" dataKey="mid" stroke={color} strokeWidth={single ? 0 : 1.8}
          isAnimationActive={false}
          dot={({ key, points: _points, ...p }) => <BoundDot key={key} {...p} color={color} />}
          activeDot={{ r: 5, fill: color }}
        />
        {/* Painted last so it reads as a crosshair over the series,
            not a stub buried under a bar. */}
        {pin.cursor}
      </ComposedChart>
      {pin.sheet}
    </div>
  );
}
