import type { ReactNode } from "react";
import { useRanking } from "@/hooks/useRanking";
import { DailyMultiLineChart, type DailyMultiLineChartProps } from "@/components/DailyMultiLineChart";
import { DailyRankedChart } from "@/components/DailyRankedChart";

interface Props extends DailyMultiLineChartProps {
  // Ranked, each series' chart is titled `rankedTitles[key]`, or
  // "<title> · <label>".
  rankedTitles?: Record<string, string>;
  // Each series' own detail in its ranked chart, keyed by series; the shared
  // `detailByDate` otherwise.
  rankedDetail?: Record<string, Map<string, ReactNode>>;
}

// Several daily series on one chart, as its page orders them: lines in date
// order (DailyMultiLineChart), or on a ranking page (hooks/useRanking) one
// ranked bar chart per series (DailyRankedChart) in its place. Opt-in — a page
// renders DailyMultiLineChart for a chart that shouldn't rank: a dozen
// directions would be a dozen charts.
export function DailyMultiSeriesChart({ rankedTitles, rankedDetail, ...props }: Props) {
  const ranking = useRanking();
  if (!ranking || (props.granularity ?? "daily") !== "daily") return <DailyMultiLineChart {...props} />;
  return <>
    {props.series.map((s) => (
      <DailyRankedChart
        key={s.key}
        title={rankedTitles?.[s.key] ?? `${props.title} · ${s.label}`}
        data={s.data}
        globalMax={s.globalMax} globalMedian={s.globalMedian} globalTotal={s.globalTotal}
        sourcesByDate={props.sourcesByDate} detailByDate={rankedDetail?.[s.key] ?? props.detailByDate}
      />
    ))}
  </>;
}
