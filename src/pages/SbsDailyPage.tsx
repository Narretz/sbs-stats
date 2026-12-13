import { useState, useMemo, useEffect } from "react";
import { Temporal } from "temporal-polyfill";
import { useSbsDatabaseContext } from "@/context/databases";
import { useTheme } from "@/hooks/useTheme";
import { DailySeriesChart } from "@/components/DailySeriesChart";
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
import { buildMetrics, SECOND_HALVES, unpairedLabel, withSecondHalves } from "@/utils/metrics";
import { chartAnchor } from "@/utils/chartAnchor";
import type { DailyRow, DailyDataPoint, GlobalStats, StatKey, Metric, EodEstimate } from "@/types";
import { siteTitle } from "@/types";
import { BarOrderSelect } from "@/components/BarOrderSelect";
import { useBarOrder } from "@/hooks/useBarOrder";
import { rankingOf, rankQueryDays, windowDayCount } from "@/utils/barOrder";


function parseWeekdays(raw: string | null): number[] {
  if (!raw) return [];
  const parsed = raw.split(",").map(Number).filter(n => Number.isInteger(n) && n >= 0 && n <= 6);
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
  for (const [k, v] of Object.entries(params)) p.set(k, v);
  const url = `${window.location.pathname}?${p.toString()}`;
  window.history.replaceState(null, "", url);
}

interface DailyPageProps {
  refreshKey?: number;
}

export function SbsDailyPage({ refreshKey }: DailyPageProps) {
  const { theme: t } = useTheme();
  const { loadState, error, queryDaily, queryGlobalStats, queryEodProjection, queryDataWindow } = useSbsDatabaseContext();
  const dataWindow = useMemo(() => queryDataWindow(), [queryDataWindow]);
  const initial = useMemo(() => getUrlParams(), []);
  useShareParams("days", "weekdays", "date");
  const [days, setDays] = useState<DayOption>(initial.days);
  // Mounted only while on: mounting the strip is what fetches its DB.
  const [showWeather, setShowWeather] = useWeatherStripPref();
  const [selectedWeekdays, setSelectedWeekdays] = useState<number[]>(initial.weekdays);
  const [selectedDate, setSelectedDate] = useState<string>(initial.date);
  const [rows, setRows] = useState<DailyRow[]>([]);
  const [globalStats, setGlobalStats] = useState<GlobalStats>({} as GlobalStats);
  const [eod, setEod] = useState<Partial<Record<StatKey, EodEstimate>>>({});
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
    if (loadState === "ready") {
      setGlobalStats(queryGlobalStats());
      setEod(queryEodProjection());
    }
  }, [loadState, queryGlobalStats, queryEodProjection, refreshKey]);

  // Ranked, every day from the first up to the window's end (utils/barOrder).
  const [order, setOrder] = useBarOrder();
  const queryDays = rankQueryDays(order, days, resolvedEndDate(selectedDate), dataWindow.minDate);

  useEffect(() => {
    if (loadState === "ready") {
      setRows(queryDaily(queryDays, selectedDate || undefined));
      setHasData(true);
    }
  }, [loadState, queryDays, selectedDate, queryDaily, refreshKey]);

  // Ranked, each pair is followed by its second half's own chart.
  const ranks = order !== "date";
  const metrics = useMemo<Metric[]>(() => {
    const paired = buildMetrics({ paired: true });
    return ranks ? withSecondHalves(paired) : paired;
  }, [ranks]);

  const todayDow = new Date(
    new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Kyiv" }) + "T12:00:00"
  ).getDay();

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
  const makeDataset = (key: StatKey): DailyDataPoint[] =>
    fillDailyRange(
      filteredRows.map((d) => ({
        date: d.date,
        value: typeof d[key] === "number" ? (d[key] as number) : null,
        is_today: d.is_today,
      })),
      dataStart,
      endDate,
      { keepDate },
    );

  return (
    <PageScaffold
      headerVariant="block"
      title={siteTitle("sbs", "Daily")}
      description={<>
        Syly bezpilotnykh system / Unmannend System Force (SBS/USF) · Latest reported value per day · From <a href="noreferer nofollow">https://sbs-group.army/</a>
        <br/>
        <span style={{ color: t.textImportant, border: `2px solid ${t.borderImportant}`, display: "inline-block", marginTop: 2, padding: 4, borderRadius: 4}}>Since 2026-03-19, the daily values are the results of the "Previous day" endpoint if the current day has passed. Older daily values reflect the results of the latest request to the "Current day" endpoint. Results often adjusted hours or even a day later.</span>
      </>}
      dataWindow={<DataWindow minDate={dataWindow.minDate} maxDate={dataWindow.maxDate} mode="sbs" />}
      controls={<>
        <DayRangeSelect options={DAY_OPTIONS} value={days} onChange={updateDays} endDate={endDate} />
        <DateNav label="End" value={selectedDate} min={WINDOW_FLOOR} max={maxSelectableDate} onChange={updateDate} onShift={shiftSelectedDate} canGoNext={canGoNext} canGoPrev={canGoPrev} />
        <MoreControls>
          <BarOrderSelect value={order} onChange={setOrder} />
          <WindowStartNav value={days} onChange={updateDays} endDate={endDate} minDate={dataWindow.minDate ?? undefined} />
          <WeekdayMultiSelect
            selected={selectedWeekdays}
            onChange={updateWeekdays}
            todayDow={todayDow}
          />
          <StatScopeToggle />
          <WeatherToggle checked={showWeather} onChange={setShowWeather} />
        </MoreControls>
      </>}
      ranking={ranking}
      loadState={loadState}
      error={error}
      hasData={hasData}
      gridChildren={[
        ...(showWeather ? [<WeatherStripDaily key="weather" startDate={startDate} endDate={endDate} />] : []),
        ...metrics.map((m: Metric) => (
        <DailySeriesChart
          key={m.id}
          title={m.label}
          data={makeDataset(m.key)}
          globalMax={globalStats[m.key]?.max ?? 0}
          globalMedian={globalStats[m.key]?.median ?? 0}
          globalTotal={globalStats[m.key]?.total ?? 0}
          wfull={m.wfull ?? false}
          data2={m.pairedKey ? makeDataset(m.pairedKey) : undefined}
          primaryLabel={m.primaryLabel}
          label2={m.pairedLabel}
          subsetLabel={m.subsetLabel}
          globalMax2={m.pairedKey ? globalStats[m.pairedKey]?.max ?? 0 : undefined}
          globalMedian2={m.pairedKey ? globalStats[m.pairedKey]?.median ?? 0 : undefined}
          globalTotal2={m.pairedKey ? globalStats[m.pairedKey]?.total ?? 0 : undefined}
          pairMode={m.pairMode}
          eod={eod[m.key] ?? null}
          eod2={m.pairedKey ? (eod[m.pairedKey] ?? null) : undefined}
          drillAnchor={m.pairedKey ? chartAnchor(unpairedLabel(m.key) ?? m.label) : undefined}
          secondary={ranks && SECOND_HALVES.has(m.key)}
        />
      ))]}
    />
  );
}
