import { useMemo, type ReactNode } from "react";
import { Bar, ReferenceLine } from "recharts";
import { noteOutline, styledBar } from "@/components/barShape";
import type { ModelBreakdownEntry, MonthlyDataPoint } from "@/types";
import { useTheme } from "@/hooks/useTheme";
import { useStatScope } from "@/hooks/useStatScope";
import { maxMedian } from "@/utils/windowStats";
import { FONTS } from "@/theme";
import { chartColors } from "@/chartColors";
import { MonthlyChartCard } from "@/components/MonthlyChartCard";
import { breakdownToRows, type SheetSource, type TooltipDescriptor, type TooltipTableRow } from "@/components/TooltipTable";
import { monthCoverage, projectionBasis } from "@/utils/monthProjection";
import { monthHeader } from "@/components/monthHeader";
import { getKyivDateString } from "@/hooks/sqlLoader";
import { partialMonth, periodChange, previousOf } from "@/utils/periodChange";
import { useRankedBars } from "@/hooks/useRanking";
import { livePeriod, rankedAxisProps } from "@/utils/barOrder";
import { InProgressKey } from "@/components/InProgressKey";

const monthKey = (date: string) => date.slice(0, 7);

interface Props {
  title: string;
  data: MonthlyDataPoint[];
  wfull: boolean;
  // Whole-dataset stats for the "all" scope. When omitted, the chart renders
  // window-scoped stats only and shows no reference lines for the "all"
  // setting (window still works since it's computed from `data`).
  globalMax?: number;
  globalMedian?: number;
  globalTotal?: number;
  // Optional per-month breakdown appended as continuation rows on the
  // tooltip. Used by the RU air-attacks aggregate "All" monthly bar chart
  // to break the total into drone / cruise / ballistic.
  breakdownByMonth?: Map<string, ModelBreakdownEntry[]>;
  /** Vocabulary for the subset absolute + subset rate columns on the
   *  breakdown rows (`interc` on RU air-attacks). See TooltipTable for
   *  the two-column derivation. */
  subsetLabel?: string;
  /** X-axis tick text (default "YYYY/MM") — see MonthlyChartCard. */
  formatTick?: (date: string) => string;
  /** Explicit x values to label — see MonthlyChartCard `ticks`. */
  xTicks?: string[];
  /** Tooltip / pinned-sheet header for one bar. Defaults to the raw date;
   *  the weekly tally names the week and quotes the source's hedge here. */
  formatHeader?: (d: MonthlyDataPoint) => ReactNode;
  /** Detail under the table, in the tooltip and the pinned sheet's body — the
   *  weekly tally's "as posted" line. Plain and muted, unlike `note`, which is
   *  a warning. Keeps the header (which the sheet's stepper repeats) to the
   *  date. */
  formatFooter?: (d: MonthlyDataPoint) => ReactNode;
  /** Keep the tooltip over a null bar, for series whose gaps the header
   *  explains (the weekly tally's "no tally posted"). */
  explainGaps?: boolean;
  // The primary source behind each month ("YYYY-MM"), linked in the pinned
  // sheet only — see TooltipDescriptor.sources.
  sourcesByDate?: Map<string, SheetSource[]>;
  /** The `sourcesByDate` key for a bar: its month by default (a monthly
   *  recap's post covers the month); the whole date for a weekly chart, whose
   *  bars are keyed by Monday. */
  sourceKey?: (date: string) => string;
  /** More about a bar, under the table and above any note, keyed like
   *  `sourcesByDate` — the RU MoD regions. Unlike `formatFooter` it is
   *  rendered as given, with no wrapper, so a node that fills the sheet's
   *  height (components/ColumnGrid) can take part in its flex column. */
  detailByDate?: Map<string, ReactNode>;
  /** The anchor the sheet's "By day →" link lands on, when the daily page
   *  titles this chart differently. Defaults to this chart's own anchor; ""
   *  opens the daily page at the top, for a chart it doesn't have. */
  drillAnchor?: string;
  /** Drawn in the second series' red: the destroyed half of a pair, charted
   *  on its own on a ranking page. */
  secondary?: boolean;
}

// Cap bar width so a chart with few data points (e.g. SBU Alfa's 3 months)
// doesn't render absurdly fat bars. With many months, recharts gives each bar
// less than this anyway and the cap is a no-op.
const MAX_BAR_SIZE = 70;

export function MonthlyBarChart({
  title, data: history, wfull, breakdownByMonth,
  globalMax, globalMedian, globalTotal, subsetLabel, formatTick, xTicks, formatHeader, formatFooter, explainGaps, sourcesByDate, sourceKey = monthKey,
  drillAnchor, detailByDate, secondary,
}: Props) {
  const { theme: t } = useTheme();
  const { scope } = useStatScope();
  const c = chartColors(t);
  const today = getKyivDateString();
  // On a ranking page (hooks/useRanking) the bars are `history` ranked, and
  // "vs prev" still reads the month before from `history`.
  const ranked = useRankedBars(history, (d) => d.projected != null || livePeriod(today)(d.date));
  const data = ranked?.bars ?? history;
  const lastIdx = data.length - 1;
  // The month in progress: the last bar, or — for a source that lags into a
  // new month (monthProjection reportingMonth) — the one with the projection.
  // Ranked, it is wherever its figure so far puts it (or nowhere), and
  // outlined; the last bar is just the lowest- (or highest-) ranked one.
  const inProgress = (d: MonthlyDataPoint, i: number) =>
    (ranked ? ranked.live.has(d.date) : i === lastIdx) || d.projected != null;
  const outlined = (d: MonthlyDataPoint) => d.note || !!ranked?.live.has(d.date);

  // Projected segment (current month's forecast) uses the alpha-suffixed
  // current-bar color — see chartColors.ts.
  const barFill = secondary ? c.destroyed : c.barDefault;
  const currentFill = secondary ? c.destroyedCurrent : c.barCurrent;
  const projectedFill = secondary ? c.destroyedProjected : c.barCurrentProjected;

  // Mirror DailyLineChart: "window" scope reads MAX/MED/TOTAL off the visible
  // data; "all" uses the whole-dataset values passed in as props (falls back
  // to window when a page doesn't supply globals).
  const win = scope === "window";
  const windowStats = useMemo(() => maxMedian(data.map((d) => d.value)), [data]);
  const max = win ? windowStats.max : (globalMax ?? windowStats.max);
  const median = win ? windowStats.median : (globalMedian ?? windowStats.median);
  const total = win ? windowStats.total : (globalTotal ?? windowStats.total);

  // A source summed from days says how many of the month's it covers — the
  // current month's included, projected or not. One whose month is its own
  // figure (SBS) names its projection's basis.
  const basisOf = (d: MonthlyDataPoint) =>
    d.days_available != null
      ? monthCoverage(d.date, today, d.days_available)
      : d.projected != null && d.projection_day != null && d.projection_days_in_month != null
        ? projectionBasis(d.projection_day, d.projection_days_in_month, d.projection_partial_day)
        : undefined;
  // A null bar with something to say — a month with no day of this metric —
  // keeps its tooltip.
  const explainEmpty = explainGaps || data.some((d) => d.value == null && basisOf(d));

  // A month with a projection is in progress, whatever the calendar says — a
  // lagging source's last month (monthProjection reportingMonth).
  const figure = (d: MonthlyDataPoint) => ({
    value: d.value, projected: d.projected,
    partial: d.projected != null || partialMonth(d.date, today, d.days_available),
  });

  const describe = (d: MonthlyDataPoint): TooltipDescriptor => {
    const entries = breakdownByMonth?.get(d.date.slice(0, 7)) ?? [];
    const prev = previousOf(history, d);
    // How many days the figure covers — see basisOf.
    const label = formatHeader ? formatHeader(d) : d.date;
    const header = monthHeader(ranked ? <>#{data.indexOf(d) + 1} · {label}</> : label, basisOf(d));
    const rows: TooltipTableRow[] = [
      {
        label: "Actual", color: barFill, value: d.value ?? null,
        projected: d.projected ?? null, dailyMedian: d.daily_median ?? null,
        vsPrev: periodChange(figure(d), prev && figure(prev)),
      },
      ...breakdownToRows(entries, t.textMuted, {
        totalForShare: d.value ?? undefined,
        prev: prev && !figure(prev).partial ? breakdownByMonth?.get(prev.date.slice(0, 7)) : undefined,
        partial: figure(d).partial,
      }),
    ];
    const detail = formatFooter?.(d);
    const fill = detailByDate?.get(sourceKey(d.date));
    const footer = detail || fill || d.note ? (
      <>
        {detail && <div style={{ color: t.textMuted, marginTop: 6, fontSize: "0.917em" }}>{detail}</div>}
        {fill}
        {d.note && (
          <div className="tooltip-note" style={{ color: t.textImportant, marginTop: 6 }}>
            ⚠ {d.note}
          </div>
        )}
      </>
    ) : null;
    return { header, rows, footer, subsetLabel, minWidth: 200, sources: sourcesByDate?.get(sourceKey(d.date)) };
  };

  const statsHeader = (
    <div style={{ display: "flex", gap: 16, marginBottom: 10, fontFamily: FONTS.mono, fontSize: 11, flexWrap: "wrap" }}>
      <span style={{ color: c.maxReference }}>▲ MAX {max.toLocaleString()}</span>
      <span style={{ color: c.medReference }}>~ MED {median.toLocaleString()}</span>
      <span style={{ color: t.textMuted }}>Σ TOTAL {total.toLocaleString()}</span>
      {ranked && ranked.live.size > 0 && (
        <InProgressKey period={data[0]?.date.length === 10 ? "week" : "month"} color={c.noteText} textColor={t.textMuted} />
      )}
    </div>
  );

  return (
    <MonthlyChartCard
      title={title} data={data} wfull={wfull || !!ranked} describe={describe} subheader={statsHeader}
      tickFormatter={ranked && data[0]?.date.length === 10 ? (date) => date : formatTick} ticks={ranked ? undefined : xTicks} formatLabel={formatHeader} showEmptyWrapper={explainEmpty}
      drillAnchor={drillAnchor} axis={ranked ? rankedAxisProps(data.length) : undefined}
    >
      <ReferenceLine y={median} stroke={c.medReference} strokeDasharray="4 4" strokeOpacity={0.5}
        label={{ value: "MED", position: "insideTopRight", fontSize: 9, fill: c.medReference, fontFamily: FONTS.mono }} />
      <Bar dataKey="value" stackId="a" name="Actual" maxBarSize={MAX_BAR_SIZE}
        shape={styledBar<MonthlyDataPoint>((d, i) => ({
          fill: inProgress(d, i) ? currentFill : barFill, ...noteOutline(outlined(d), c.noteText),
        }))} />
      <Bar dataKey="gap" stackId="a" name="Projected" maxBarSize={MAX_BAR_SIZE}
        shape={styledBar<MonthlyDataPoint>((d, i) => ({ fill: inProgress(d, i) ? projectedFill : "transparent" }))} />
    </MonthlyChartCard>
  );
}
