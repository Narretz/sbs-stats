import { useEffect, useMemo, useState } from "react";
import { useUaLossesRuModDatabaseContext } from "@/sites/uaLossesRuMod/context";
import { useMonthlyMetricGrid } from "@/hooks/useMonthlyMetricGrid";
import { MonthlyBarChart } from "@/components/MonthlyBarChart";
import { DataWindow } from "@/components/DataWindow";
import { MoreControls } from "@/components/MoreControls";
import { StatScopeToggle } from "@/components/StatScopeToggle";
import { MonthWindowControls } from "@/components/MonthWindowControls";
import { PageScaffold } from "@/components/PageScaffold";
import { noDaysMonth, padTrailingMonthly } from "@/utils/padTrailing";
import { maxMedian } from "@/utils/windowStats";
import { armourBreakdown } from "@/utils/armourBreakdown";
import { afterPaint } from "@/utils/afterPaint";
import {
  UA_LOSSES_RU_MOD_METRIC_KEYS,
  UA_LOSSES_RU_MOD_TARGET_KEYS,
  UA_LOSSES_RU_MOD_METRIC_LABELS,
  type ModelBreakdownEntry,
  type UaLossesRuModMetricKey,
  type MonthlyDataPoint,
  siteTitle,
} from "@/types";
import { BarOrderSelect } from "@/components/BarOrderSelect";
import { useBarOrder } from "@/hooks/useBarOrder";

interface Props {
  refreshKey?: number;
}

// Synthetic "all targets" total, as on the GSUA losses page: every category
// except POWs. That includes the munitions shot down — GSUA's total counts its
// cruise missiles and UAVs (mostly shot down too) the same way.
const TARGETS_KEYS = UA_LOSSES_RU_MOD_TARGET_KEYS;
const sumTargets = (r: Partial<Record<UaLossesRuModMetricKey, number | null>>): number =>
  TARGETS_KEYS.reduce((s, k) => s + (typeof r[k] === "number" ? (r[k] as number) : 0), 0);

export function UaLossesRuModMonthlyPage({ refreshKey }: Props) {
  const { loadState, error, queryMonthly, queryDataWindow } = useUaLossesRuModDatabaseContext();
  // Run after a paint, as the daily page's queries are: see there.
  const [dataWindow, setDataWindow] = useState<{ minDate: string | null; maxDate: string | null }>({ minDate: null, maxDate: null });
  useEffect(() => {
    if (loadState !== "ready") return;
    return afterPaint(() => setDataWindow(queryDataWindow()));
  }, [loadState, queryDataWindow, refreshKey]);
  const [order, setOrder] = useBarOrder();
  const { allRows, rows, hasData, yr, allStats, ranking } = useMonthlyMetricGrid({
    loadState, queryMonthly, refreshKey, keys: UA_LOSSES_RU_MOD_METRIC_KEYS, order,
  });

  const endMonth = yr.endMonth;

  // Felix's itemisation of the MoD's armour figure, per month (see the daily page).
  const armourByMonth = useMemo(() => {
    const m = new Map<string, ModelBreakdownEntry[]>();
    for (const d of rows) m.set(d.date, armourBreakdown(d.armour, d));
    return m;
  }, [rows]);

  // Whole-dataset stats for the synthetic total (off the un-sliced rows, like
  // the per-metric stats the hook computes).
  const targetsStats = useMemo(() => maxMedian(allRows.map(sumTargets)), [allRows]);

  // Synthetic dataset: per month, sum the target categories — including their
  // current-month projections (sum of the per-metric linear / weekday-weighted
  // projections), so the projected segment and the tooltip comparison carry over.
  const makeTargetsDataset = (): MonthlyDataPoint[] =>
    padTrailingMonthly<MonthlyDataPoint>(
      rows.map((d) => {
        const value = sumTargets(d);
        const isCurrent = d.projection_day != null;
        const projected = isCurrent
          ? TARGETS_KEYS.reduce((s, k) => s + (d[`${k}_projected`] ?? 0), 0)
          : undefined;
        return {
          date: d.date,
          value,
          gap: projected != null ? projected - value : undefined,
          projected,
          projection_day: d.projection_day ?? undefined,
          projection_days_in_month: d.projection_days_in_month ?? undefined,
          projection_partial_day: d.projection_partial_day,
          daily_median: d.targets_daily_median,
          days_available: d.targets_days,
        };
      }),
      endMonth,
      noDaysMonth,
    );
  const makeDataset = (key: UaLossesRuModMetricKey): MonthlyDataPoint[] =>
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

  return (
    <PageScaffold
      title={siteTitle("ua-losses-ru-mod-john-felix", "Monthly")}
      description={<>Monthly sums of the Ukrainian losses claimed by the Russian Ministry of Defence · compiled by John Felix (<a href="https://x.com/NedSnow2019" rel="nofollow external" target="_blank">@NedSnow2019</a>) in a <a href="https://docs.google.com/spreadsheets/d/1U1kZiRglakIO_rfyYaR2cNaD2DUNCGKWv60iDPspgFs" rel="nofollow external" target="_blank">Google Sheet</a> from the MoD's reports · Russian claims, unverified</>}
      dataWindow={<DataWindow minDate={dataWindow.minDate} maxDate={dataWindow.maxDate} mode="ua-losses-ru-mod" />}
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
      ranking={ranking}
      loadState={loadState}
      error={error}
      hasData={hasData}
      loadingMessage="Loading RU MoD reports database …"
      gridChildren={<>
        {UA_LOSSES_RU_MOD_METRIC_KEYS.map((k) => (
          <MonthlyBarChart
            key={k}
            title={UA_LOSSES_RU_MOD_METRIC_LABELS[k]}
            data={makeDataset(k)}
            wfull={k === "personnel"}
            breakdownByMonth={k === "armour" ? armourByMonth : undefined}
            globalMax={allStats[k]?.max ?? 0}
            globalMedian={allStats[k]?.median ?? 0}
            globalTotal={allStats[k]?.total ?? 0}
          />
        ))}
        <MonthlyBarChart
          key="targets-total"
          title="All Targets — excl. POWs (synthetic)"
          data={makeTargetsDataset()}
          wfull
          globalMax={targetsStats.max}
          globalMedian={targetsStats.median}
          globalTotal={targetsStats.total}
        />
      </>}
    />
  );
}
