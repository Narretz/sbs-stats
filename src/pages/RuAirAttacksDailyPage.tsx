import { useState, useMemo, useEffect } from "react";
import { Temporal } from "temporal-polyfill";
import { SUBSET_LABEL } from "@/tooltipLabels";
import { useRuAirAttacksDatabaseContext } from "@/context/databases";
import { DailySeriesChart } from "@/components/DailySeriesChart";
import { airAttackSourcesByDate, type AirAttackRow } from "@/utils/sources";
import type { SheetSource } from "@/components/TooltipTable";
import { DataWindow } from "@/components/DataWindow";
import { PageScaffold } from "@/components/PageScaffold";
import { useShareParams } from "@/hooks/useShareParams";
import { WeekdayMultiSelect } from "@/components/WeekdayMultiSelect";
import { StatScopeToggle } from "@/components/StatScopeToggle";
import { DateNav } from "@/components/DateNav";
import { WindowStartNav } from "@/components/WindowStartNav";
import { MoreControls } from "@/components/MoreControls";
import { WeatherStripDaily } from "@/components/WeatherStripDaily";
import { WeatherToggle } from "@/components/WeatherToggle";
import { useWeatherStripPref } from "@/hooks/useWeatherStripPref";
import { DayRangeSelect } from "@/components/DayRangeSelect";
import { DAY_OPTIONS, type DayOption, windowStartDate, parseDaysParam, clampDays, WINDOW_FLOOR, filterDailyRows, weekdayPredicate } from "@/utils/dayRange";
import { fillDailyRange, resolvedEndDate } from "@/utils/padTrailing";
import {
  AIR_IMPACT_KEYS,
  AIR_IMPACT_LABELS,
  ATTACK_DB_CATEGORIES,
  ATTACK_CATEGORY_LABELS,
  FEATURED_MODELS,
  UNDISCLOSED_NOTE,
  UNDISCLOSED_PARTIAL_NOTE,
  type AirImpactKey,
  type AttackCategoryKey,
  type AttackDbCategory,
  type ModelBreakdownEntry,
  type RuAirAttacksDailyRow,
  type RuAirAttacksGlobalStats,
  type RuAirAttacksModelDailyRow,
  siteTitle,
} from "@/types";
import { BarOrderSelect } from "@/components/BarOrderSelect";
import { useBarOrder } from "@/hooks/useBarOrder";
import { rankingOf, rankQueryDays, windowDayCount } from "@/utils/barOrder";


function parseWeekdays(raw: string | null): number[] {
  if (!raw) return [];
  const parsed = raw.split(",").map(Number).filter((n) => Number.isInteger(n) && n >= 0 && n <= 6);
  return [...new Set(parsed)].sort((a, b) => a - b);
}

function parseDate(raw: string | null): string {
  return raw && /^\d{4}-\d{2}-\d{2}$/.test(raw) ? raw : "";
}

function getUrlParams() {
  const p = new URLSearchParams(window.location.search);
  return {
    // Clamped on the way in rather than after mount: a `days` straight from
    // the URL gets one query and one chart padded to it before anything
    // downstream could correct it.
    days: parseDaysParam(p.get("days"), resolvedEndDate(parseDate(p.get("date")))),
    weekdays: parseWeekdays(p.get("weekdays")),
    date: parseDate(p.get("date")),
  };
}

function setUrlParams(params: Record<string, string>) {
  const p = new URLSearchParams(window.location.search);
  for (const [k, v] of Object.entries(params)) {
    if (v === "") p.delete(k);
    else p.set(k, v);
  }
  window.history.replaceState(null, "", `${window.location.pathname}?${p.toString()}`);
}

interface Props {
  refreshKey?: number;
}

export function RuAirAttacksDailyPage({ refreshKey }: Props) {
  const { loadState, error, queryDaily, queryGlobalStats, queryDailyByModel, queryDailyBreakdownByCategory, queryDailyAggBreakdown, querySourceRows, queryDataWindow } = useRuAirAttacksDatabaseContext();
  const dataWindow = useMemo(() => queryDataWindow(), [queryDataWindow]);

  const initial = useMemo(() => getUrlParams(), []);
  useShareParams("days", "weekdays", "date");
  const [days, setDays] = useState<DayOption>(initial.days);
  // Mounted only while on: mounting the strip is what fetches its DB.
  const [showWeather, setShowWeather] = useWeatherStripPref();
  const [selectedWeekdays, setSelectedWeekdays] = useState<number[]>(initial.weekdays);
  const [selectedDate, setSelectedDate] = useState<string>(initial.date);

  const [rows, setRows] = useState<RuAirAttacksDailyRow[]>([]);
  const [modelRows, setModelRows] = useState<Record<string, RuAirAttacksModelDailyRow[]>>({});
  const [breakdowns, setBreakdowns] = useState<Record<AttackDbCategory, Map<string, ModelBreakdownEntry[]>>>({} as Record<AttackDbCategory, Map<string, ModelBreakdownEntry[]>>);
  const [allBreakdown, setAllBreakdown] = useState<Map<string, ModelBreakdownEntry[]>>(new Map());
  const [sourceRows, setSourceRows] = useState<AirAttackRow[]>([]);
  const [globalStats, setGlobalStats] = useState<RuAirAttacksGlobalStats>({} as RuAirAttacksGlobalStats);
  const [hasData, setHasData] = useState(false);

  const updateDays = (d: DayOption) => {
    const capped = clampDays(d, endDate);
    setDays(capped);
    setUrlParams({ days: String(capped) });
  };
  const updateDate = (d: string) => {
    setSelectedDate(d);
    // A window is measured back from its end, so moving the end earlier
    // pushes the start earlier by the same amount. Shorten it instead of
    // letting it cross the floor.
    const capped = clampDays(days, resolvedEndDate(d));
    setDays(capped);
    setUrlParams({ date: d, days: String(capped) });
  };
  const updateWeekdays = (next: number[]) => {
    setSelectedWeekdays(next);
    setUrlParams({ weekdays: next.join(",") });
  };

  useEffect(() => {
    if (loadState === "ready") setGlobalStats(queryGlobalStats());
  }, [loadState, queryGlobalStats, refreshKey]);

  // Ranked, every day from the first up to the window's end (utils/barOrder).
  const [order, setOrder] = useBarOrder();
  const queryDays = rankQueryDays(order, days, resolvedEndDate(selectedDate), dataWindow.minDate);

  useEffect(() => {
    if (loadState === "ready") {
      setRows(queryDaily(queryDays, selectedDate || undefined));
      const m: Record<string, RuAirAttacksModelDailyRow[]> = {};
      for (const model of FEATURED_MODELS) {
        m[model] = queryDailyByModel(model, queryDays, selectedDate || undefined);
      }
      setModelRows(m);
      const b = {} as Record<AttackDbCategory, Map<string, ModelBreakdownEntry[]>>;
      for (const cat of ATTACK_DB_CATEGORIES) {
        b[cat] = queryDailyBreakdownByCategory(cat, queryDays, selectedDate || undefined);
      }
      setBreakdowns(b);
      setAllBreakdown(queryDailyAggBreakdown(queryDays, selectedDate || undefined));
      setSourceRows(querySourceRows(queryDays, selectedDate || undefined));
      setHasData(true);
    }
  }, [loadState, queryDays, selectedDate, queryDaily, queryDailyByModel, queryDailyBreakdownByCategory, queryDailyAggBreakdown, querySourceRows, refreshKey]);

  // The posts behind each chart's figures: all of them, a category's, a model's
  // (exact match, as its series counts).
  const sources = useMemo(() => ({
    all: airAttackSourcesByDate(sourceRows),
    ...Object.fromEntries(ATTACK_DB_CATEGORIES.map((cat) => [cat, airAttackSourcesByDate(sourceRows, (r) => r.category === cat)])),
    ...Object.fromEntries(FEATURED_MODELS.map((model) => [`model:${model}`, airAttackSourcesByDate(sourceRows, (r) => r.model === model)])),
    // The reports that gave a "locations hit" figure.
    impacts: airAttackSourcesByDate(sourceRows, (r) => r.has_impacts === 1),
  }) as Record<string, Map<string, SheetSource[]>>, [sourceRows]);

  const todayDow = new Date(new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Kyiv" }) + "T12:00:00").getDay();
  const maxSelectableDate = new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Kyiv" });

  const shiftSelectedDate = (delta: number) => {
    const base = selectedDate || Temporal.Now.plainDateISO("Europe/Kyiv").toString();
    const next = Temporal.PlainDate.from(base).add({ days: delta }).toString();
    if (next > maxSelectableDate || next < WINDOW_FLOOR) return;
    updateDate(next);
  };
  const canGoNext = selectedDate !== "" && selectedDate < maxSelectableDate;
  // "live" sits at today, so there is always a day behind it.
  const canGoPrev = selectedDate === "" || selectedDate > WINDOW_FLOOR;

  const filteredRows = useMemo(() => filterDailyRows(rows, { selectedDate, days: queryDays, weekdays: selectedWeekdays }), [rows, selectedWeekdays, selectedDate, queryDays]);

  const endDate = resolvedEndDate(selectedDate);
  const startDate = windowStartDate(endDate, days);
  // Weekday filter is intentional — don't pad dates that the user filtered out.
  const keepDate = weekdayPredicate(selectedWeekdays);
  const dataStart = windowStartDate(endDate, queryDays);
  const ranking = rankingOf(order, windowDayCount(endDate, days, keepDate));
  // A category UA withheld outright arrives as null and charts as a gap; one
  // whose withheld report still gave the intercepts, and "all", chart the sum
  // of what *was* disclosed. Either way the point carries the caveat, so the
  // tooltip explains the gap (or the understated total) rather than leaving
  // the reader to infer a quiet day.
  const undisclosedNote = (d: RuAirAttacksDailyRow, key: AttackCategoryKey): string | undefined => {
    const withheld = d.undisclosed ?? [];
    if (!withheld.length) return undefined;
    if (key === "all") return UNDISCLOSED_PARTIAL_NOTE;
    if (!withheld.includes(key as AttackDbCategory)) return undefined;
    return d[`${key}_launched`] == null ? UNDISCLOSED_NOTE : UNDISCLOSED_PARTIAL_NOTE;
  };
  const series = (key: AttackCategoryKey, metric: "launched" | "intercepted") =>
    fillDailyRange(
      filteredRows.map((d) => ({
        date: d.date,
        value: typeof d[`${key}_${metric}`] === "number" ? (d[`${key}_${metric}`] as number) : null,
        is_today: d.is_today,
        note: undisclosedNote(d, key),
      })),
      dataStart,
      endDate,
      { keepDate },
    );

  // "Hits at N locations, debris at M" — null on a day no report gave it.
  const impactSeries = (key: AirImpactKey) =>
    fillDailyRange(
      filteredRows.map((d) => ({ date: d.date, value: d[key], is_today: d.is_today })),
      dataStart,
      endDate,
      { keepDate },
    );
  // Reported only since 2025-05-24: a window before that has no chart for it.
  const hasImpacts = filteredRows.some((d) => d.impact_hit != null || d.impact_debris != null);

  const filterModelRows = (mrows: RuAirAttacksModelDailyRow[]) =>
    filterDailyRows(mrows, { selectedDate, days: queryDays, weekdays: selectedWeekdays });
  const modelSeries = (model: string, metric: "launched" | "intercepted") =>
    fillDailyRange(
      filterModelRows(modelRows[model] ?? []).map((r) => ({
        date: r.date,
        value: r[metric],
        is_today: r.is_today,
      })),
      dataStart,
      endDate,
      { keepDate },
    );

  return (
    <PageScaffold
      headerVariant="block"
      title={siteTitle("ru-air-attacks-gsua", "Daily")}
      description={<>Launched vs intercepted, per Ukrainian Air Force reports, and — since May 2025 — how many locations the strikes hit or showered with debris · source: piterfm / Kaggle <a target="_blank" href="https://www.kaggle.com/datasets/piterfm/massive-missile-attacks-on-ukraine" rel="nofollow external">"Massive Missile Attacks on Ukraine"</a> · Updated approximately once per week</>}
      dataWindow={<DataWindow minDate={dataWindow.minDate} maxDate={dataWindow.maxDate} mode="ru-air-attacks" />}
      controls={<>
        <DayRangeSelect options={DAY_OPTIONS} value={days} onChange={updateDays} endDate={endDate} />
        <DateNav label="End" value={selectedDate} min={WINDOW_FLOOR} max={maxSelectableDate} onChange={updateDate} onShift={shiftSelectedDate} canGoNext={canGoNext} canGoPrev={canGoPrev} />
        <MoreControls>
          <BarOrderSelect value={order} onChange={setOrder} />
          <WindowStartNav value={days} onChange={updateDays} endDate={endDate} minDate={dataWindow.minDate ?? undefined} />
          <WeekdayMultiSelect selected={selectedWeekdays} onChange={updateWeekdays} todayDow={todayDow} />
          <StatScopeToggle />
          <WeatherToggle checked={showWeather} onChange={setShowWeather} />
        </MoreControls>
      </>}
      ranking={ranking}
      loadState={loadState}
      error={error}
      hasData={hasData}
      loadingMessage="Loading RU air-attacks database…"
      gridChildren={<>
        {showWeather && <WeatherStripDaily key="weather" startDate={startDate} endDate={endDate} />}
          {/* Combined: total launched per day (single line), full width.
              Tooltip carries a per-category breakdown for the hovered date. */}
          <DailySeriesChart
            key="all"
            title="All — Drones + Missiles · Launched"
            data={series("all", "launched")}
            globalMax={globalStats.all?.launched.max ?? 0}
            globalMedian={globalStats.all?.launched.median ?? 0}
            globalTotal={globalStats.all?.launched.total ?? 0}
            breakdownByDate={allBreakdown}
            subsetLabel={SUBSET_LABEL.intercepted}
            wfull
            sourcesByDate={sources.all}
          />
          {/* What the strikes did, per the same reports: locations hit and
              locations hit by falling debris, one figure per report. */}
          {hasImpacts && AIR_IMPACT_KEYS.map((k) => (
            <DailySeriesChart
              key={k}
              title={AIR_IMPACT_LABELS[k]}
              data={impactSeries(k)}
              globalMax={globalStats.impacts?.[k].max ?? 0}
              globalMedian={globalStats.impacts?.[k].median ?? 0}
              globalTotal={globalStats.impacts?.[k].total ?? 0}
              wfull={false}
              sourcesByDate={sources.impacts}
            />
          ))}
          {/* Per category: launched (area) with intercepted as a filled subset.
              Tooltip carries a top-N model breakdown for the hovered date. */}
          {ATTACK_DB_CATEGORIES.map((cat) => (
            <DailySeriesChart
              key={cat}
              title={ATTACK_CATEGORY_LABELS[cat]}
              data={series(cat, "launched")}
              data2={series(cat, "intercepted")}
              primaryLabel="Launched"
              label2="Intercepted"
              pairMode="subset"
              subsetLabel={SUBSET_LABEL.intercepted}
              globalMax={globalStats[cat]?.launched.max ?? 0}
              globalMedian={globalStats[cat]?.launched.median ?? 0}
              globalTotal={globalStats[cat]?.launched.total ?? 0}
              globalMax2={globalStats[cat]?.intercepted.max ?? 0}
              globalMedian2={globalStats[cat]?.intercepted.median ?? 0}
              globalTotal2={globalStats[cat]?.intercepted.total ?? 0}
              breakdownByDate={breakdowns[cat]}
              wfull={false}
              sourcesByDate={sources[cat]}
            />
          ))}
          {/* Per featured model: bundled "X and Y" rows aren't counted here, so
              standalone-model attribution may read low when piterfm reports a
              mixed-strike row instead of breaking it apart. Reference-line
              stats are window-scoped (no all-time bundle is precomputed for
              per-model series). */}
          {FEATURED_MODELS.map((model) => {
            const ld = modelSeries(model, "launched");
            const id = modelSeries(model, "intercepted");
            const stats = (xs: typeof ld) => {
              const vs = xs.map((p) => p.value).filter((v): v is number => typeof v === "number").sort((a, b) => a - b);
              return {
                max: vs.length ? vs[vs.length - 1] : 0,
                median: vs.length ? vs[Math.floor(vs.length / 2)] : 0,
                total: vs.reduce((s, n) => s + n, 0),
              };
            };
            const ls = stats(ld);
            const is = stats(id);
            return (
              <DailySeriesChart
                key={`model-${model}`}
                title={model}
                data={ld}
                data2={id}
                primaryLabel="Launched"
                label2="Intercepted"
                pairMode="subset"
                globalMax={ls.max}
                globalMedian={ls.median}
                globalTotal={ls.total}
                globalMax2={is.max}
                globalMedian2={is.median}
                globalTotal2={is.total}
                wfull={false}
                sourcesByDate={sources[`model:${model}`]}
              />
            );
          })}
      </>}
    />
  );
}
