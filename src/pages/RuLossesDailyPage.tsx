import { useState, useMemo, useEffect } from "react";
import { Temporal } from "temporal-polyfill";
import { useRuLossesDatabaseContext } from "@/context/databases";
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
import { ruLossesNote } from "@/utils/ruLossesNotes";
import {
  RU_LOSSES_METRIC_KEYS,
  RU_LOSSES_METRIC_LABELS,
  type RuLossesDailyRow,
  type RuLossesGlobalStats,
  type RuLossesMetricKey,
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

export function RuLossesDailyPage({ refreshKey }: Props) {
  const { loadState, error, queryDaily, queryGlobalStats, queryDataWindow } = useRuLossesDatabaseContext();
  const dataWindow = useMemo(() => queryDataWindow(), [queryDataWindow]);

  const initial = useMemo(() => getUrlParams(), []);
  useShareParams("days", "weekdays", "date");
  const [days, setDays] = useState<DayOption>(initial.days);
  // Mounted only while on: mounting the strip is what fetches its DB.
  const [showWeather, setShowWeather] = useWeatherStripPref();
  const [selectedWeekdays, setSelectedWeekdays] = useState<number[]>(initial.weekdays);
  const [selectedDate, setSelectedDate] = useState<string>(initial.date);

  const [rows, setRows] = useState<RuLossesDailyRow[]>([]);
  const [globalStats, setGlobalStats] = useState<RuLossesGlobalStats>({} as RuLossesGlobalStats);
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
      setHasData(true);
    }
  }, [loadState, queryDays, selectedDate, queryDaily, refreshKey]);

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
  const makeDataset = (key: RuLossesMetricKey) =>
    fillDailyRange(
      filteredRows.map((d) => ({
        date: d.date,
        value: typeof d[key] === "number" ? (d[key] as number) : null,
        is_today: d.is_today,
        note: ruLossesNote(d.date, key),
      })),
      dataStart,
      endDate,
      { keepDate },
    );

  return (
    <PageScaffold
      headerVariant="block"
      title={siteTitle("ru-losses-gsua", "Daily")}
      description={<>Daily Russian losses reported by the Ukrainian General Staff · source: <a href="https://github.com/PetroIvaniuk/2022-Ukraine-Russia-War-Dataset" rel="nofollow external" target="_blank">PetroIvaniuk dataset</a> / <a href="https://mod.gov.ua/en/news" rel="nofollow external" target="_blank">Ukrainian Ministry of Defense</a></>}
      dataWindow={<DataWindow minDate={dataWindow.minDate} maxDate={dataWindow.maxDate} mode="ru-losses" />}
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
      loadingMessage="Loading RU losses database…"
      gridChildren={[
        ...(showWeather ? [<WeatherStripDaily key="weather" startDate={startDate} endDate={endDate} />] : []),
        ...RU_LOSSES_METRIC_KEYS.map((k) => (
        <DailySeriesChart
          key={k}
          title={RU_LOSSES_METRIC_LABELS[k]}
          data={makeDataset(k)}
          globalMax={globalStats[k]?.max ?? 0}
          globalMedian={globalStats[k]?.median ?? 0}
          globalTotal={globalStats[k]?.total ?? 0}
          wfull={k === "personnel"}
        />
      ))]}
    />
  );
}
