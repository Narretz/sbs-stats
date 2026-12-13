import { useEffect, useMemo, useState } from "react";
import { useGsuaDatabaseContext } from "@/context/databases";
import { useMonthlyMonthRange } from "@/hooks/useMonthlyMonthRange";
import { MonthlyBarChart } from "@/components/MonthlyBarChart";
import { DirectionCoverageChart } from "@/components/DirectionCoverageChart";
import { DataWindow } from "@/components/DataWindow";
import { MoreControls } from "@/components/MoreControls";
import { StatScopeToggle } from "@/components/StatScopeToggle";
import { MonthWindowControls } from "@/components/MonthWindowControls";
import { PageScaffold } from "@/components/PageScaffold";
import { useShareParams } from "@/hooks/useShareParams";
import { noDaysMonth, padTrailingMonthly } from "@/utils/padTrailing";
import { CheckboxMultiSelect } from "@/components/CheckboxMultiSelect";
import { DailyMultiLineChart, type LineSeries } from "@/components/DailyMultiLineChart";
import { axisLabel, axisSeries, directionColor, directionOptions, directionsTitle, parseDirectionsParam } from "@/utils/gsuaDirections";
import { getKyivDateString } from "@/hooks/sqlLoader";
import { maxMedian } from "@/utils/windowStats";
import {
  GSUA_METRIC_KEYS,
  GSUA_METRIC_LABELS,
  type GsuaMetricKey,
  type GsuaMonthlyRow,
  type GsuaDirectionCoverageRow,
  type MonthlyDataPoint,
  siteTitle,
} from "@/types";
import { BarOrderSelect } from "@/components/BarOrderSelect";
import { useBarOrder } from "@/hooks/useBarOrder";
import { rankingOf } from "@/utils/barOrder";

interface Props {
  refreshKey?: number;
}

function setDirectionParam(dirs: string[]) {
  const p = new URLSearchParams(window.location.search);
  if (dirs.length) p.set("direction", dirs.join(","));
  else p.delete("direction");
  window.history.replaceState(null, "", `${window.location.pathname}?${p.toString()}`);
}

export function GsuaMonthlyPage({ refreshKey }: Props) {
  const {
    loadState, error, queryMonthly, queryDirectionCoverageMonthly, queryDataWindow,
    queryDirectionList,
  } = useGsuaDatabaseContext();
  const [dataWindow, setDataWindow] = useState<{ minDate: string | null; maxDate: string | null; latestSnapshotAt: string | null }>({ minDate: null, maxDate: null, latestSnapshotAt: null });
  useEffect(() => { queryDataWindow().then(setDataWindow); }, [queryDataWindow]);
  const [allRows, setAllRows] = useState<GsuaMonthlyRow[]>([]);
  const [coverageRows, setCoverageRows] = useState<GsuaDirectionCoverageRow[]>([]);
  const [hasData, setHasData] = useState(false);
  const [directionList, setDirectionList] = useState<string[]>([]);
  const [selectedDirections, setSelectedDirections] = useState<string[]>(
    () => parseDirectionsParam(new URLSearchParams(window.location.search).get("direction")),
  );
  useShareParams("direction");
  const updateDirections = (dirs: string[]) => {
    setSelectedDirections(dirs);
    setDirectionParam(dirs);
  };
  const yr = useMonthlyMonthRange({ count: allRows.length, first: allRows[0]?.date ?? "" });
  const [order, setOrder] = useBarOrder();
  const rows = useMemo(() => yr.view(allRows, order), [allRows, yr, order]);
  const ranking = rankingOf(order, yr.slice(allRows).length);

  useEffect(() => {
    if (loadState !== "ready") return;
    let cancelled = false;
    (async () => {
      const [monthly, coverage, list] = await Promise.all([
        queryMonthly(),
        queryDirectionCoverageMonthly(),
        queryDirectionList(),
      ]);
      if (cancelled) return;
      setAllRows(monthly);
      setCoverageRows(coverage);
      setDirectionList(list);
      setHasData(true);
    })();
    return () => { cancelled = true; };
  }, [loadState, queryMonthly, queryDirectionCoverageMonthly, queryDirectionList, refreshKey]);


  // Coverage rows are keyed by "YYYY-MM"; filter to the same year-range slice
  // the metric grid uses so the two views agree on what's shown.
  const filteredCoverageRows = useMemo(() => {
    if (rows.length === 0) return coverageRows;
    const months = new Set(rows.map((r) => r.date));
    return coverageRows.filter((r) => months.has(r.date));
  }, [coverageRows, rows]);

  // Whole-dataset stats per metric, from un-sliced rows so the "all" stat
  // scope reflects the full history (not just the year-range window).
  const allStats = useMemo(() => {
    const out: Record<string, { max: number; median: number; total: number }> = {};
    for (const k of GSUA_METRIC_KEYS) {
      out[k] = maxMedian(allRows.map((r) => (typeof r[k] === "number" ? r[k] : null)));
    }
    return out;
  }, [allRows]);

  const endMonth = yr.endMonth;
  const makeDataset = (key: GsuaMetricKey): MonthlyDataPoint[] =>
    padTrailingMonthly<MonthlyDataPoint>(
      rows.map((d) => {
        const value = typeof d[key] === "number" ? d[key] : null;
        const projected = d[`${key}_projected`];
        return {
          date: d.date,
          value,
          gap: projected != null && value != null ? projected - value : undefined,
          projected,
          projection_day: d.projection_day ?? undefined,
          projection_days_in_month: d.projection_days_in_month ?? undefined,
          projection_partial_day: d.projection_partial_day,
          daily_median: d[`${key}_daily_median`],
          days_available: d[`${key}_days`],
        };
      }),
      endMonth,
      noDaysMonth,
    );

  // A picked direction's months: its share of the coverage stack the page
  // already loads (see utils/gsuaDirections.ts) — the month-range slice for
  // the bars, all months for the "All data" stats. The month still running is
  // marked, as everywhere else.
  const currentMonth = getKyivDateString().slice(0, 7);
  const directionMonths = (axis: string, rowsIn: GsuaDirectionCoverageRow[]) =>
    axisSeries(rowsIn, axis, (r) => (r.date === currentMonth ? "Month so far." : undefined))
      .map((p) => ({ ...p, is_today: p.date === currentMonth }));
  const oneDirection = selectedDirections.length === 1 ? selectedDirections[0] : null;
  const directionSeries = (): LineSeries[] =>
    selectedDirections.map((axis) => ({
      key: axis, label: axisLabel(axis), color: directionColor(directionList, axis, selectedDirections),
      data: directionMonths(axis, filteredCoverageRows),
    }));
  const directionBarChart = (axis: string) => {
    const stats = maxMedian(directionMonths(axis, coverageRows).map((p) => p.value));
    return (
      <MonthlyBarChart
        key={axis}
        title={`Attacks · ${axisLabel(axis)}`}
        data={padTrailingMonthly(directionMonths(axis, filteredCoverageRows).map((p) => ({ date: p.date, value: p.value, note: p.note })), endMonth)}
        wfull
        globalMax={stats.max}
        globalMedian={stats.median}
        globalTotal={stats.total}
      />
    );
  };

  return (
    <PageScaffold
      title={siteTitle("ru-attacks-gsua", "Monthly", selectedDirections.length ? directionsTitle(selectedDirections) : undefined)}
      description={<>Monthly sums of daily totals from Ukrainian General Staff reports. Current month shows end-of-month projection. Parsed deterministically from Telegram <a href="https://t.me/GeneralStaffZSU" rel="nofollow external" target="_blank">@GeneralStaffZSU</a>. May be incomplete or incorrect.</>}
      dataWindow={<DataWindow minDate={dataWindow.minDate} maxDate={dataWindow.maxDate} mode="gsua" latestSnapshotAt={dataWindow.latestSnapshotAt} />}
      // No window picker → no scope toggle either; see StatScopeToggle.
      controls={yr.hidden ? undefined : (
        <>
          <MonthWindowControls yr={yr} min={allRows[0]?.date ?? ""} />
          <MoreControls>
            <BarOrderSelect value={order} onChange={setOrder} />
            <StatScopeToggle />
          </MoreControls>
        </>
      )}
      filters={
        <CheckboxMultiSelect
          label="Direction"
          testId="direction-picker"
          allLabel="All Ukraine (overview)"
          options={directionOptions(directionList)}
          selected={selectedDirections}
          onChange={updateDirections}
        />
      }
      ranking={ranking}
      loadState={loadState}
      error={error}
      hasData={hasData}
      loadingMessage="Loading GSUA database…"
      gridChildren={<>
        {selectedDirections.length === 0 && (<>
        {GSUA_METRIC_KEYS.map((k) => (
          <MonthlyBarChart
            key={k}
            title={GSUA_METRIC_LABELS[k]}
            data={makeDataset(k)}
            wfull={k === "combat_engagements"}
            globalMax={allStats[k]?.max ?? 0}
            globalMedian={allStats[k]?.median ?? 0}
            globalTotal={allStats[k]?.total ?? 0}
          />
        ))}
        {filteredCoverageRows.length > 0 && (
          <DirectionCoverageChart
            data={filteredCoverageRows}
            wfull
            granularity="monthly"
          />
        )}
        </>)}
        {oneDirection && (<>
          {directionBarChart(oneDirection)}
        </>)}
        {/* Several: side by side per month, one bar each. */}
        {selectedDirections.length > 1 && (<>
          <DailyMultiLineChart title="Attacks by direction" series={directionSeries()} granularity="monthly" style="bar" wfull />
        </>)}
      </>}
    />
  );
}
