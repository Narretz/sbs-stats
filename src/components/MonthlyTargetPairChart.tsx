import { useMemo } from "react";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid,
  ReferenceLine,
} from "recharts";
import { noteOutline, styledBar } from "@/components/barShape";
import { useTheme } from "@/hooks/useTheme";
import { useStatScope } from "@/hooks/useStatScope";
import { maxMedian, pooledRate } from "@/utils/windowStats";
import { FONTS } from "@/theme";
import { LazyChartArea } from "@/components/LazyChartArea";
import { ChartCardTitle } from "@/components/ChartCardTitle";
import { chartAnchor } from "@/utils/chartAnchor";
import { chartColors } from "@/chartColors";
import { breakdownToRows, type TooltipDescriptor, type TooltipTableRow } from "@/components/TooltipTable";
import { usePinnedChart } from "@/components/usePinnedChart";
import type { ModelBreakdownEntry } from "@/types";
import { projectionBasis } from "@/utils/monthProjection";
import { getKyivDateString } from "@/hooks/sqlLoader";
import { partialMonth, periodChange, previousOf } from "@/utils/periodChange";
import { useRankedBars } from "@/hooks/useRanking";
import { livePeriod, rankedAxisProps } from "@/utils/barOrder";
import { InProgressKey } from "@/components/InProgressKey";

export interface MonthlyTargetPairDataPoint {
  date: string;
  hit_value: number;
  hit_gap?: number;
  hit_projected?: number;
  destroyed_value: number;
  destroyed_gap?: number;
  destroyed_projected?: number;
  projection_day?: number;
  projection_days_in_month?: number;
  projection_partial_day?: boolean;
  /** Each series' median day of the month (utils/dailyMedian), for a source
   *  with daily figures. */
  hit_daily_median?: number;
  destroyed_daily_median?: number;
  /** Optional caveat (e.g. this month contains attacks reported without
   *  figures). Outlines the bar and shows the text under the tooltip rows —
   *  same treatment MonthlyBarChart gives its notes. */
  note?: string;
}

interface Props {
  title: string;
  data: MonthlyTargetPairDataPoint[];
  wfull?: boolean;
  primaryLabel?: string;
  secondaryLabel?: string;
  showRatio?: boolean;
  // Optional per-month model breakdown (YYYY-MM → entries). When provided,
  // the tooltip appends per-model continuation rows under the standard
  // hit/destroyed rows. Used by the RU air-attacks category charts.
  breakdownByMonth?: Map<string, ModelBreakdownEntry[]>;
  /** Vocabulary for the subset absolute + subset rate columns (`Dest` on
   *  hit/destroyed, `interc` on launched/intercepted, `Killed` on
   *  Personnel). See TooltipTable for the two-column derivation. */
  subsetLabel?: string;
  // Whole-dataset stats for the "all" stat scope, primary (hit/launched) and
  // optional secondary (destroyed/intercepted). When omitted on either side
  // the chart falls back to the window-scoped values computed from `data`.
  globalMax?: number;
  globalMedian?: number;
  globalTotal?: number;
  globalMax2?: number;
  globalMedian2?: number;
  globalTotal2?: number;
  /** The anchor the sheet's "By day →" link lands on, when the daily page
   *  titles this chart differently. Defaults to this chart's own anchor; ""
   *  opens the daily page at the top, for a chart it doesn't have. */
  drillAnchor?: string;
}

function describeMonth({
  d, prev, t, c, primaryLabel, secondaryLabel, showRatio, breakdownByMonth,
  subsetLabel,
}: {
  d: MonthlyTargetPairDataPoint;
  /** The month before, for the "vs prev" column. */
  prev?: MonthlyTargetPairDataPoint;
  t: ReturnType<typeof useTheme>["theme"];
  c: ReturnType<typeof chartColors>;
  primaryLabel: string;
  secondaryLabel: string;
  showRatio: boolean;
  breakdownByMonth?: Map<string, ModelBreakdownEntry[]>;
  subsetLabel?: string;
}): TooltipDescriptor {
  const entries = breakdownByMonth?.get(d.date.slice(0, 7)) ?? [];
  const today = getKyivDateString();
  // A month with a projection is in progress, whatever the calendar says — a
  // lagging source's last month (monthProjection reportingMonth).
  const partial = d.hit_projected != null || partialMonth(d.date, today);
  const prevPartial = prev == null || prev.hit_projected != null || partialMonth(prev.date, today);
  const change = (cur: number | null | undefined, projected: number | null | undefined, before: number | null | undefined) =>
    periodChange({ value: cur, projected, partial }, prev && { value: before, partial: prevPartial });
  // Collapse to one aggregate row when the chart uses the Subset column
  // (hit/destroyed or launched/intercepted semantic). Same rationale as
  // DailyLineChart: the standalone Destroyed / Intercepted row becomes
  // redundant with the Subset column that breakdown rows already fill.
  // The subset/hit rate is derived by TooltipTable from `subset/value`,
  // so `showRatio=false` needs to explicitly null out `subset` to hide it.
  const useCollapsedSubset = subsetLabel !== undefined;
  // The month-end projection and the median day get rows of their own rather
  // than columns: a column holds one figure per row, and the collapsed row
  // carries two (hit + subset). As rows they fill the same Value / subset /
  // rate columns, so the subset's projection and median, and their rates,
  // come for free.
  const rows: TooltipTableRow[] = useCollapsedSubset
    ? [
        {
          label: primaryLabel, color: c.damaged,
          value: d.hit_value ?? null,
          subset: showRatio ? (d.destroyed_value ?? null) : null,
          vsPrev: change(d.hit_value, d.hit_projected, prev?.hit_value),
        },
        ...(d.hit_projected != null ? [{
          label: "Projected", color: c.damaged,
          value: d.hit_projected,
          subset: showRatio ? (d.destroyed_projected ?? null) : null,
        }] : []),
        ...(d.hit_daily_median != null ? [{
          label: "Daily median", color: c.damaged,
          value: d.hit_daily_median,
          subset: showRatio ? (d.destroyed_daily_median ?? null) : null,
        }] : []),
      ]
    : [
        {
          label: primaryLabel, color: c.damaged,
          value: d.hit_value ?? null,
          projected: d.hit_projected ?? null,
          dailyMedian: d.hit_daily_median ?? null,
          vsPrev: change(d.hit_value, d.hit_projected, prev?.hit_value),
        },
        {
          label: secondaryLabel, color: c.destroyed,
          value: d.destroyed_value ?? null,
          projected: d.destroyed_projected ?? null,
          dailyMedian: d.destroyed_daily_median ?? null,
          vsPrev: change(d.destroyed_value, d.destroyed_projected, prev?.destroyed_value),
        },
      ];
  rows.push(...breakdownToRows(entries, t.textMuted, {
    totalForShare: d.hit_value ?? undefined,
    prev: prev && !prevPartial ? breakdownByMonth?.get(prev.date.slice(0, 7)) : undefined,
    partial,
  }));
  // "X of Y days" is appended to the date so it reads as month-in-progress
  // context alongside the tile label, not as a bolted-on footer caption.
  // Rendered smaller (fontSize 10) so the primary date stays the anchor.
  const header = d.projection_day != null && d.projection_days_in_month != null ? (
    <>
      <div style={{display: 'flex', justifyContent: 'space-between'}}>
      <span>{d.date}</span>
      <span style={{ fontSize: 10, marginLeft: 6 }}>
        {projectionBasis(d.projection_day, d.projection_days_in_month, d.projection_partial_day)}
      </span>
    </div>
    </>
  ) : d.date;
  const footer = d.note ? (
    <div className="tooltip-note" style={{ color: t.textImportant, marginTop: 6 }}>
      ⚠ {d.note}
    </div>
  ) : null;
  return { header, rows, footer, subsetLabel, minWidth: 240 };
}

export function MonthlyTargetPairChart({
  title,
  data: history,
  wfull = false,
  primaryLabel = "Hit",
  secondaryLabel = "Destroyed",
  showRatio = true,
  breakdownByMonth,
  globalMax, globalMedian, globalTotal,
  globalMax2, globalMedian2, globalTotal2,
  subsetLabel,
  drillAnchor,
}: Props) {
  const { theme: t } = useTheme();
  const anchor = chartAnchor(title);
  const { scope } = useStatScope();
  const c = chartColors(t);
  // On a ranking page (hooks/useRanking) the bars are `history` ranked by the
  // primary series, the second drawn beside it; "vs prev" still reads the
  // month before from `history`.
  const today = getKyivDateString();
  const ranked = useRankedBars(history, (d) => d.hit_projected != null || livePeriod(today)(d.date), (d) => d.hit_value);
  const data = ranked?.bars ?? history;
  const lastIdx = data.length - 1;
  // The month in progress: the last bar, or — for a source that lags into a
  // new month (monthProjection reportingMonth) — the one with the projection.
  // Ranked, it is wherever its figure so far puts it (or nowhere), and
  // outlined; the last bar is just the last-ranked one.
  const inProgress = (d: MonthlyTargetPairDataPoint, i: number) =>
    (ranked ? ranked.live.has(d.date) : i === lastIdx) || d.hit_projected != null;
  const liveOutline = (d: MonthlyTargetPairDataPoint) => noteOutline(ranked?.live.has(d.date), c.noteText);

  const win = scope === "window";
  const primaryWin = useMemo(() => maxMedian(data.map((d) => d.hit_value)), [data]);
  const secondaryWin = useMemo(() => maxMedian(data.map((d) => d.destroyed_value)), [data]);
  const max = win ? primaryWin.max : (globalMax ?? primaryWin.max);
  const median = win ? primaryWin.median : (globalMedian ?? primaryWin.median);
  const total = win ? primaryWin.total : (globalTotal ?? primaryWin.total);
  const max2 = win ? secondaryWin.max : (globalMax2 ?? secondaryWin.max);
  const median2 = win ? secondaryWin.median : (globalMedian2 ?? secondaryWin.median);
  const total2 = win ? secondaryWin.total : (globalTotal2 ?? secondaryWin.total);
  // Average subset rate (destroyed / killed / intercepted % of hit) over the
  // same scope as the other stats; shown wherever the tooltip carries the
  // per-month rate.
  const windowRate = useMemo(
    () => pooledRate(data.map((d) => d.hit_value), data.map((d) => d.destroyed_value)),
    [data],
  );
  const avgRate = !(showRatio && subsetLabel !== undefined) ? null
    : win || globalTotal == null || globalTotal2 == null ? windowRate
    : (globalTotal > 0 ? (globalTotal2 / globalTotal) * 100 : null);
  // Both halves route through c.damaged / c.destroyed, the app-wide
  // blue-main / red-second pair — see chartColors.ts.
  const hitProjectedFill = c.damagedProjected;
  const destroyedProjectedFill = c.destroyedProjected;

  const pin = usePinnedChart({
    chartId: anchor || title,
    title,
    data,
    xOf: (d) => d.date,
    describe: (d) => {
      const desc = describeMonth({
        d, prev: previousOf(history, d), t, c, primaryLabel, secondaryLabel, showRatio, breakdownByMonth, subsetLabel,
      });
      return ranked ? { ...desc, header: <>#{data.indexOf(d) + 1} · {desc.header}</> } : desc;
    },
    periodOf: (d) => d.date.slice(0, 7),
    drillAnchor,
  });

  return (
    <div className="chart-card" id={anchor || undefined} {...pin.cardProps} style={{
      background: t.surface,
      border: `1px solid ${t.surfaceBorder}`,
      borderRadius: 8,
      padding: "18px 16px 12px",
      gridColumn: wfull || ranked ? "1 / -1" : undefined,
      animation: "fadeIn 0.3s ease both",
      boxShadow: "0 1px 4px rgba(0,0,0,0.06)",
    }}>
      <ChartCardTitle title={title} anchor={anchor} marginBottom={4} />
      <div style={{ display: "flex", rowGap: 8, columnGap: 12, marginBottom: 10, fontFamily: FONTS.mono, fontSize: 11, flexWrap: "wrap" }}>
        <span style={{ color: c.damaged }}>● {primaryLabel}</span>
        <span style={{ color: c.maxReference }}>▲ MAX {max.toLocaleString()}</span>
        <span style={{ color: c.medReference }}>~ MED {median.toLocaleString()}</span>
        <span style={{ color: t.textMuted }}>Σ TOTAL {total.toLocaleString()}</span>
        <span style={{ color: c.destroyed, marginLeft: 12 }}>● {secondaryLabel}</span>
        <span style={{ color: c.destroyed }}>▲ MAX {max2.toLocaleString()}</span>
        <span style={{ color: c.destroyed, opacity: 0.7 }}>~ MED {median2.toLocaleString()}</span>
        <span style={{ color: c.destroyed, opacity: 0.7 }}>Σ TOTAL {total2.toLocaleString()}</span>
        {avgRate != null && (
          <span style={{ color: c.destroyed }} title={`${secondaryLabel} as a share of ${primaryLabel}, Σ${secondaryLabel} / Σ${primaryLabel}`}>
            ⌀ {subsetLabel!.toUpperCase()} {avgRate.toFixed(1)}%
          </span>
        )}
        {ranked && ranked.live.size > 0 && <InProgressKey period="month" color={c.noteText} textColor={t.textMuted} />}
      </div>
      <LazyChartArea height={220}>
        <BarChart responsive style={{ width: "100%", height: 220 }}
          data={data}
          margin={{ top: 8, right: 8, left: -10, bottom: 0 }}
          barGap={2}
          {...pin.chartProps}
        >
          <CartesianGrid strokeDasharray="2 4" stroke={c.grid} />
          <XAxis
            dataKey="date"
            tick={{ fontSize: 10, fill: t.textMuted, fontFamily: FONTS.mono }}
            tickLine={false}
            axisLine={false}
            tickFormatter={(v: string) => v.slice(0, 7).replace("-", "/")}
            {...(ranked ? rankedAxisProps(data.length) : {})}
          />
          <YAxis allowDecimals={false} tick={{ fontSize: 10, fill: t.textMuted, fontFamily: FONTS.mono }} tickLine={false} axisLine={false} />
          <ReferenceLine y={median} stroke={c.medReference} strokeDasharray="4 4" strokeOpacity={0.5}
            label={{ value: "MED", position: "insideTopRight", fontSize: 9, fill: c.medReference, fontFamily: FONTS.mono }} />
          {pin.tooltip}
  
          <Bar dataKey="hit_value" stackId="hit" name={primaryLabel}
            shape={styledBar<MonthlyTargetPairDataPoint>((d, i) => ({
              fill: inProgress(d, i) ? c.barCurrent : c.damaged, ...noteOutline(d.note || ranked?.live.has(d.date), c.noteText),
            }))} />
          <Bar dataKey="hit_gap" stackId="hit" name={`${primaryLabel} Projected`}
            shape={styledBar<MonthlyTargetPairDataPoint>((d, i) => ({ fill: inProgress(d, i) ? hitProjectedFill : "transparent" }))} />

          <Bar dataKey="destroyed_value" stackId="destroyed" name={secondaryLabel}
            shape={styledBar<MonthlyTargetPairDataPoint>((d, i) => ({ fill: inProgress(d, i) ? c.destroyedCurrent : c.destroyed, ...liveOutline(d) }))} />
          <Bar dataKey="destroyed_gap" stackId="destroyed" name={`${secondaryLabel} Projected`}
            shape={styledBar<MonthlyTargetPairDataPoint>((d, i) => ({ fill: inProgress(d, i) ? destroyedProjectedFill : "transparent" }))} />
          {/* Painted last so it reads as a crosshair over the series,
              not a stub buried under a bar. */}
          {pin.cursor}
        </BarChart>
      </LazyChartArea>
      {pin.sheet}
    </div>
  );
}
