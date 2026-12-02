import { useRanking } from "@/hooks/useRanking";
import { DailyLineChart, type DailyLineChartProps } from "@/components/DailyLineChart";
import { DailyRankedChart } from "@/components/DailyRankedChart";

// A daily series — one, or a pair (hit and destroyed, launched and
// intercepted) — as its page orders it: a line in date order
// (DailyLineChart), or on a ranking page (hooks/useRanking) bars highest or
// lowest first (DailyRankedChart), since a line through days out of date order
// joins nothing. Pages render this rather than either chart, so a new daily
// chart ranks with the rest of its page.
export function DailySeriesChart(props: DailyLineChartProps) {
  const ranking = useRanking();
  if (!ranking) return <DailyLineChart {...props} />;
  const { data2, primaryLabel, label2 } = props;
  return (
    <DailyRankedChart
      title={props.title} data={props.data}
      // A diff's label names its band, not the day's figure the pair ranks by.
      label={props.primaryIsDiff ? "Total" : primaryLabel ?? (data2 ? "Hit" : undefined)}
      globalMax={props.globalMax} globalMedian={props.globalMedian} globalTotal={props.globalTotal}
      data2={data2} label2={data2 ? (label2 ?? "Destroyed") : undefined}
      globalMax2={props.globalMax2} globalMedian2={props.globalMedian2} globalTotal2={props.globalTotal2}
      subsetLabel={props.pairMode === "sum" ? undefined : props.subsetLabel}
      breakdownByDate={props.breakdownByDate} sourcesByDate={props.sourcesByDate} detailByDate={props.detailByDate}
      secondary={props.secondary}
      // Today's end-of-day estimate, stacked on today's bar.
      eod={props.eod} eod2={props.eod2}
    />
  );
}
