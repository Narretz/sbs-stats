import { Bar } from "recharts";
import { noteOutline, styledBar } from "@/components/barShape";
import { InProgressKey } from "@/components/InProgressKey";
import { useTheme } from "@/hooks/useTheme";
import { FONTS } from "@/theme";
import { chartColors } from "@/chartColors";
import { MonthlyChartCard } from "@/components/MonthlyChartCard";
import { getKyivDateString } from "@/hooks/sqlLoader";
import { partialMonth, periodChange, previousOf } from "@/utils/periodChange";
import { useRankedBars } from "@/hooks/useRanking";
import { livePeriod, rankedAxisProps } from "@/utils/barOrder";
import type { SheetSource, TooltipDescriptor, TooltipTableRow } from "@/components/TooltipTable";

// `total` is included so the tooltip can show it explicitly, even though
// (destroyed + damaged) equals it by construction (SBU's own phrasing).
export interface TargetsStackPoint {
  date: string;
  destroyed: number | null;
  damaged: number | null;
  total: number | null;
}

interface Props {
  title: string;
  data: TargetsStackPoint[];
  wfull?: boolean;
  // The primary source behind each month ("YYYY-MM"), linked in the pinned
  // sheet only — see TooltipDescriptor.sources.
  sourcesByDate?: Map<string, SheetSource[]>;
}

// Same cap as MonthlyBarChart — keeps few-bar charts from rendering absurdly fat.
const MAX_BAR_SIZE = 70;

export function TargetsStackedChart({ title, data: history, wfull, sourcesByDate }: Props) {
  const { theme: t } = useTheme();
  const c = chartColors(t);
  // On a ranking page (hooks/useRanking) the bars are `history` ranked by the
  // total; "vs prev" still reads the month before from `history`.
  const ranked = useRankedBars(history, (d) => livePeriod(getKyivDateString())(d.date), (d) => d.total);
  const data = ranked?.bars ?? history;
  // The month in progress: the last bar, or ranked, wherever its total so far
  // puts it (or nowhere), outlined.
  const lastIdx = data.length - 1;
  const inProgress = (d: TargetsStackPoint, i: number) => (ranked ? ranked.live.has(d.date) : i === lastIdx);
  const liveOutline = (d: TargetsStackPoint) => noteOutline(ranked?.live.has(d.date), c.noteText);

  const describe = (d: TargetsStackPoint): TooltipDescriptor => {
    const totalN = d.total ?? 0;
    const pctOf = (v: number | null): number | null =>
      v != null && totalN > 0 ? (v / totalN) * 100 : null;
    const prev = previousOf(history, d);
    const today = getKyivDateString();
    const change = (k: "total" | "destroyed" | "damaged") => periodChange(
      { value: d[k], partial: partialMonth(d.date, today) },
      prev && { value: prev[k], partial: partialMonth(prev.date, today) },
    );
    // Total on top (bold), components below with per-component share of
    // total. The share column is added automatically because the component
    // rows populate `share`.
    const rows: TooltipTableRow[] = [
      { label: "Total", color: t.text, value: d.total, emphasis: "bold", vsPrev: change("total") },
      { label: "Destroyed", color: c.destroyed, value: d.destroyed, share: pctOf(d.destroyed), vsPrev: change("destroyed"), separatorAbove: true },
      { label: "Damaged", color: c.damaged, value: d.damaged, share: pctOf(d.damaged), vsPrev: change("damaged") },
    ];
    return { header: ranked ? <>#{data.indexOf(d) + 1} · {d.date}</> : d.date, rows, minWidth: 220, sources: sourcesByDate?.get(d.date.slice(0, 7)) };
  };

  // `destroyed` on the bottom (the "permanent" half), `damaged` on top —
  // reading bottom-up matches "fully neutralised → partially neutralised".
  return (
    <MonthlyChartCard
      title={title}
      data={data}
      wfull={wfull || !!ranked}
      describe={describe}
      axis={ranked ? rankedAxisProps(data.length) : undefined}
      legend={[
        { label: "Destroyed", color: c.destroyed },
        { label: "Damaged", color: c.damaged },
      ]}
      subheader={ranked && ranked.live.size > 0 ? (
        <div style={{ fontFamily: FONTS.mono, fontSize: 11, marginBottom: 10 }}>
          <InProgressKey period="month" color={c.noteText} textColor={t.textMuted} />
        </div>
      ) : undefined}
    >
      <Bar dataKey="destroyed" stackId="a" name="Destroyed" maxBarSize={MAX_BAR_SIZE}
        shape={styledBar<TargetsStackPoint>((d, i) => ({ fill: inProgress(d, i) ? c.destroyedCurrent : c.destroyed, ...liveOutline(d) }))} />
      <Bar dataKey="damaged" stackId="a" name="Damaged" maxBarSize={MAX_BAR_SIZE}
        shape={styledBar<TargetsStackPoint>((d, i) => ({ fill: inProgress(d, i) ? c.barCurrent : c.damaged, ...liveOutline(d) }))} />
    </MonthlyChartCard>
  );
}
