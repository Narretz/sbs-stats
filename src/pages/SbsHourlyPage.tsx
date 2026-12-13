import { useState, useMemo, useEffect } from "react";
import { hourHistories, type HourHistory } from "@/utils/hourlyTooltip";
import { Temporal } from "temporal-polyfill";
import { useSbsDatabaseContext } from "@/context/databases";
import { useTheme } from "@/hooks/useTheme";
import { HourlyLineChart, type TooltipSortMode } from "@/components/HourlyLineChart";
import { DataWindow } from "@/components/DataWindow";
import { PageScaffold } from "@/components/PageScaffold";
import { useShareParams } from "@/hooks/useShareParams";
import { WeekdayMultiSelect } from "@/components/WeekdayMultiSelect";
import { StatScopeToggle } from "@/components/StatScopeToggle";
import { DateNav } from "@/components/DateNav";
import { WindowStartNav } from "@/components/WindowStartNav";
import { MoreControls } from "@/components/MoreControls";
import { WeatherStripHourly } from "@/components/WeatherStripHourly";
import { WeatherToggle } from "@/components/WeatherToggle";
import { useWeatherStripPref } from "@/hooks/useWeatherStripPref";
import { DayRangeSelect } from "@/components/DayRangeSelect";
import { TooltipSortSelect } from "@/components/TooltipSortSelect";
import { DAY_OPTIONS, type DayOption, parseDaysParam, clampDays, WINDOW_FLOOR, filterDailyRows } from "@/utils/dayRange";
import { resolvedEndDate } from "@/utils/padTrailing";
import { buildMetrics } from "@/utils/metrics";
import type { DailyRow, DailyDaySeries, Stat, StatKey, Metric, EodEstimate } from "@/types";
import { siteTitle } from "@/types";
import { maxMedian } from "@/utils/windowStats";
import { lastReadingsByDay } from "@/utils/hourlyDayTotal";

// A destroyed chart borrows its hit counterpart's scale so the two are
// visually comparable (destroyed is always a subset of hit).
function scaleSourceKey(key: StatKey): StatKey | null {
  if (key === "total_targets_destroyed") return "total_targets_hit";
  if (key.startsWith("destroyed_")) return ("hit_" + key.slice("destroyed_".length)) as StatKey;
  return null;
}

const SORT_OPTIONS: TooltipSortMode[] = ["value", "date"];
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
  const s = p.get("sort");
  return {
    // Clamped on the way in rather than after mount: a `days` straight from
    // the URL gets one query and one chart padded to it before anything
    // downstream could correct it.
    days: parseDaysParam(p.get("days"), resolvedEndDate(parseDate(p.get("date")))),
    sort: (SORT_OPTIONS.includes(s as TooltipSortMode) ? s : "value") as TooltipSortMode,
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

interface HourlyPageProps {
  refreshKey?: number;
}

export function SbsHourlyPage({ refreshKey }: HourlyPageProps) {
  const { theme: t } = useTheme();
  const { loadState, error, queryHourly, queryHourlyAll, queryEodSteps, queryDataWindow } = useSbsDatabaseContext();
  const dataWindow = useMemo(() => queryDataWindow(), [queryDataWindow]);
  const initial = useMemo(() => getUrlParams(), []);
  useShareParams("days", "weekdays", "date", "sort");
  const [days, setDays] = useState<DayOption>(initial.days);
  // Mounted only while on: mounting the strip is what fetches its DB.
  const [showWeather, setShowWeather] = useWeatherStripPref();
  const [rows, setRows] = useState<DailyRow[]>([]);
  const [allRows, setAllRows] = useState<DailyRow[]>([]);
  const [eod, setEod] = useState<Partial<Record<StatKey, EodEstimate[]>>>({});
  const [hasData, setHasData] = useState(false);
  const [tooltipSort, setTooltipSort] = useState<TooltipSortMode>(initial.sort);
  const [selectedWeekdays, setSelectedWeekdays] = useState<number[]>(initial.weekdays);
  const [selectedDate, setSelectedDate] = useState<string>(initial.date);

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
  const updateSort = (s: TooltipSortMode) => { setTooltipSort(s); setUrlParams({ sort: s }); };
  const updateWeekdays = (next: number[]) => {
    setSelectedWeekdays(next);
    setUrlParams({ weekdays: next.join(",") });
  };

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
  // The window the charts actually cover, and what the start-date field is
  // derived against: the picked day, or today when the picker is on "live".
  const endDate = resolvedEndDate(selectedDate);

  useEffect(() => {
    if (loadState === "ready") {
      setAllRows(queryHourlyAll());
      setEod(queryEodSteps());
    }
  }, [loadState, queryHourlyAll, queryEodSteps, refreshKey]);

  // The ALL scope's stats, read like the window's: each day's last reading on
  // the chart, as collected — not the settled figure (queryGlobalStats, the
  // daily page's), whose next-morning revisions the hourly lines never show.
  // See utils/hourlyDayTotal.
  const statsFor = useMemo(() => {
    const cache = new Map<StatKey, Stat>();
    return (key: StatKey): Stat => {
      let s = cache.get(key);
      if (!s) cache.set(key, (s = maxMedian(lastReadingsByDay(allRows, key))));
      return s;
    };
  }, [allRows]);

  // Per metric, every reading per hour — built on the first hover that asks
  // for it, since most of the ~60 charts are never hovered.
  const allHoursFor = useMemo(() => {
    const cache = new Map<StatKey, Map<number, HourHistory>>();
    return (key: StatKey) => {
      let h = cache.get(key);
      if (!h) {
        h = hourHistories(allRows.map((r) => ({
          date: r.date, hour: r.hour, value: typeof r[key] === "number" ? (r[key] as number) : null,
        })));
        cache.set(key, h);
      }
      return h;
    };
  }, [allRows]);

  useEffect(() => {
    if (loadState === "ready") {
      setRows(queryHourly(days, selectedDate || undefined));
      setHasData(true);
    }
  }, [loadState, days, selectedDate, queryHourly, refreshKey]);

  // How far the SBS figures for the strip's day have got — the latest hour
  // with a reading, not the weather data's.
  const sbsHour = useMemo(() => {
    const hours = rows.filter((r) => r.date === endDate).map((r) => r.hour);
    return hours.length ? Math.max(...hours) : null;
  }, [rows, endDate]);

  const todayDow = new Date(
    new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Kyiv" }) + "T12:00:00"
  ).getDay();

  const metrics = useMemo<Metric[]>(() => buildMetrics(), []);

  const filteredRows = useMemo(() => filterDailyRows(rows, { selectedDate, days, weekdays: selectedWeekdays }), [rows, selectedWeekdays, selectedDate, days]);

  const makeDataset = (key: StatKey): DailyDaySeries[] => {
    const map = new Map<string, DailyDaySeries>();
    for (const row of filteredRows) {
      if (!map.has(row.date)) map.set(row.date, { date: row.date, is_today: row.is_today, points: [] });
      map.get(row.date)!.points.push({
        hour: row.hour,
        value: typeof row[key] === "number" ? (row[key] as number) : null,
      });
    }
    for (const s of map.values()) s.points.sort((a, b) => a.hour - b.hour);
    return Array.from(map.values()).sort((a, b) => {
      if (a.is_today) return 1;
      if (b.is_today) return -1;
      return a.date.localeCompare(b.date);
    });
  };

  return (
    <PageScaffold
      headerVariant="block"
      title={siteTitle("sbs", "Hourly")}
      description={<>
        Syly bezpilotnykh system / Unmannend System Force (SBS/USF) · Each line = one day · X-axis = hour · From <a href="noreferer nofollow">https://sbs-group.army/</a>
                    <br/>
        <span style={{ color: t.textImportant, border: `2px solid ${t.borderImportant}`, display: "inline-block", marginTop: 2, padding: 4, borderRadius: 4}}>The hourly values are recorded exactly as they were at the time of collection, and may be inaccurate because of delayed scheduling. They are also not updated after the current day is over (especially the daily totals are often updated late in the day, or in the next day)</span>
      </>}
      dataWindow={<DataWindow minDate={dataWindow.minDate} maxDate={dataWindow.maxDate} mode="sbs" />}
      controls={<>
        <DayRangeSelect options={DAY_OPTIONS} value={days} onChange={updateDays} endDate={endDate} />
        <DateNav label="End" value={selectedDate} min={WINDOW_FLOOR} max={maxSelectableDate} onChange={updateDate} onShift={shiftSelectedDate} canGoNext={canGoNext} canGoPrev={canGoPrev} />
        <MoreControls>
          <WindowStartNav value={days} onChange={updateDays} endDate={endDate} minDate={dataWindow.minDate ?? undefined} />
          <WeekdayMultiSelect
            selected={selectedWeekdays}
            onChange={updateWeekdays}
            todayDow={todayDow}
          />
          <StatScopeToggle />
          <TooltipSortSelect value={tooltipSort} onChange={updateSort} />
          <WeatherToggle checked={showWeather} onChange={setShowWeather} />
        </MoreControls>
      </>}
      loadState={loadState}
      error={error}
      hasData={hasData}
      gridChildren={[
        // The day the charts highlight: the picked end date, or today.
        ...(showWeather ? [<WeatherStripHourly key="weather" date={endDate} sbsHour={sbsHour} />] : []),
        ...metrics.map((m: Metric) => {
        const srcKey = scaleSourceKey(m.key);
        return (
          <HourlyLineChart
            key={m.id}
            title={m.label}
            data={makeDataset(m.key)}
            globalMax={statsFor(m.key).max}
            globalMedian={statsFor(m.key).median}
            globalTotal={statsFor(m.key).total}
            wfull={m.wfull ?? false}
            tooltipSort={tooltipSort}
            highlight={!!selectedDate}
            selectedDate={selectedDate}
            eodSteps={eod[m.key] ?? null}
            allHours={() => allHoursFor(m.key)}
            pairedData={srcKey ? makeDataset(srcKey) : undefined}
            pairedGlobalMax={srcKey ? statsFor(srcKey).max : undefined}
          />
        );
      })]}
    />
  );
}
