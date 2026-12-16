import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTheme } from "@/hooks/useTheme";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { useDatabaseSbs } from "@/hooks/useDatabaseSbs";
import { useDatabaseSbsUnits } from "@/hooks/useDatabaseSbsUnits";
import { useDatabaseGsua } from "@/hooks/useDatabaseGsua";
import { useDatabaseRuLosses } from "@/hooks/useDatabaseRuLosses";
import { useDatabaseUaLosses } from "@/hooks/useDatabaseUaLosses";
import { useUaLossesRuModDb } from "@/sites/uaLossesRuMod";
import { useDatabaseRuMod } from "@/hooks/useDatabaseRuMod";
import { useDatabaseRuAirAttacks } from "@/hooks/useDatabaseRuAirAttacks";
import { useDatabaseSbuAlfa } from "@/hooks/useDatabaseSbuAlfa";
import { useDatabaseRubikon } from "@/hooks/useDatabaseRubikon";
import { useDatabaseMediazona } from "@/hooks/useDatabaseMediazona";
import { useDatabaseZelenskyWeekly } from "@/hooks/useDatabaseZelenskyWeekly";
import { DailyMultiLineChart, type LineSeries, type YAxisMode, type ChartGranularity, type ChartStyle } from "@/components/DailyMultiLineChart";
import { DayRangeSelect } from "@/components/DayRangeSelect";
import { MonthRangeSelect } from "@/components/MonthRangeSelect";
import { DateNav } from "@/components/DateNav";
import { StatScopeToggle } from "@/components/StatScopeToggle";
import { MetricPicker } from "@/components/MetricPicker";
import { RefreshIndicator } from "@/components/RefreshIndicator";
import {
  AppHeader, AppHeaderGroup, Brand, SitePicker, ThemeToggle,
} from "@/components/AppHeaderParts";
import { DAY_OPTIONS, type DayOption, WINDOW_FLOOR, clampDays } from "@/utils/dayRange";
import { resolvedEndDate } from "@/utils/padTrailing";
import { MONTH_OPTIONS, type MonthOption } from "@/utils/monthRange";
import { WEEK_OPTIONS, type WeekOption, weeklyWindow } from "@/utils/weekRange";
import { CORRELATION_HELP, correlationText, pairCorrelation, pairsOnChart, type Correlation } from "@/utils/correlation";
import { STAT_SCOPE_PARAM, useStatScope } from "@/hooks/useStatScope";
import { useStableBy } from "@/hooks/useStableBy";
import {
  DEFAULT_CUMULATIVE, DEFAULT_DAYS, DEFAULT_SCOPE, DEFAULT_Y_MODE,
  chartsFetchSignature, defaultChartName, defaultWindowFor, isDefaultCharts, newChartUid,
  parseCharts, parseMetricsLegacy, serializeCharts, type ChartConfig,
} from "@/home/charts";
import { qualitativeColor } from "@/chartColors";
import { findMetric, setSbsUnitNames, type CombinedMetric, type MetricSource } from "@/utils/combinedMetrics";
import { coverageStats, fetchCombinedDaily, fetchCombinedMonthly, fetchCombinedWeekly, fetchCombinedGlobalStats, isGsuaCoverageKey, statsForMetric, type GlobalStatsBundle } from "@/utils/combinedQuery";
import type { DailyDataPoint, SbsUnit, Site } from "@/types";
import { sbsUnitLabel } from "@/types";
import { FONTS } from "@/theme";

// Metrics are assigned colors by selection order within a chart, from the
// app's shared qualitative palette (see chartColors.ts). The chart list
// itself — the curated defaults and the `charts=` codec — lives in
// @/home/charts.

function parseDate(raw: string | null): string {
  return raw && /^\d{4}-\d{2}-\d{2}$/.test(raw) ? raw : "";
}

function parseYMode(raw: string | null): YAxisMode {
  return raw === "log" || raw === "normalized" ? raw : "linear";
}

function parseCumulative(raw: string | null): boolean {
  return raw === "1";
}


function getUrlParams() {
  const p = new URLSearchParams(window.location.search);
  const legacyMetrics = parseMetricsLegacy(p.get("metrics"));
  // `?days=` is deliberately NOT read here. Windows are per-chart and live in
  // `charts=`; the param belongs to the daily and hourly SITE pages, which all
  // write their time window to it. Going home clears only `site` / `page` /
  // `view`, so theirs rides along on the URL the same way `weekdays` and
  // `months` do — and the homepage leaves all three alone.
  //
  // It did once mean "every daily chart's window" here, and was still honoured
  // as that, which made walking home from a 60-day SBS view silently retune
  // the curated charts to 60 days and then strip the param.
  return {
    date: parseDate(p.get("date")),
    yMode: p.get("y") != null ? parseYMode(p.get("y")) : DEFAULT_Y_MODE,
    cumulative: p.get("cum") != null ? parseCumulative(p.get("cum")) : DEFAULT_CUMULATIVE,
    charts: parseCharts(p.get("charts"), legacyMetrics),
  };
}

function setUrlParams(params: Record<string, string>) {
  const p = new URLSearchParams(window.location.search);
  for (const [k, v] of Object.entries(params)) {
    if (v === "") p.delete(k);
    else p.set(k, v);
  }
  const qs = p.toString();
  const url = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
  window.history.replaceState(null, "", url);
}

interface Props {
  onGoToSite: (site: Site) => void;
}

export function HomePage({ onGoToSite }: Props) {
  const { theme: t } = useTheme();
  useDocumentTitle();
  const initial = useMemo(() => getUrlParams(), []);

  const [selectedDate, setSelectedDate] = useState<string>(initial.date);
  const [yMode, setYMode] = useState<YAxisMode>(initial.yMode);
  const [cumulative, setCumulative] = useState<boolean>(initial.cumulative);
  const [charts, setCharts] = useState<ChartConfig[]>(initial.charts);

  // StatScope lives in a global URL-backed context (`base=`) so it is shared
  // with per-site pages. On homepage mount, apply the JSON-default scope unless
  // the URL names one. Later toggles flow through StatScopeToggle as usual.
  const { scope, setScope } = useStatScope();
  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    const named = p.has(STAT_SCOPE_PARAM) || p.get("scope") === "all" || p.get("scope") === "window";
    if (!named && DEFAULT_SCOPE !== scope) setScope(DEFAULT_SCOPE);
    // intentionally on mount only
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Are all global settings + the chart list at their JSON defaults? Used by
  // the homepage's "showing curated defaults" notice. Per-chart granularity +
  // window are folded into isDefaultCharts.
  const showingDefaults =
    scope === DEFAULT_SCOPE &&
    yMode === DEFAULT_Y_MODE &&
    cumulative === DEFAULT_CUMULATIVE &&
    isDefaultCharts(charts);

  // Clear the legacy `metrics=` param once on mount if we migrated it, and
  // re-serialize charts onto the URL if that produced non-default state.
  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    let dirty = false;
    if (p.has("metrics")) { p.delete("metrics"); dirty = true; }
    if (dirty) {
      if (!isDefaultCharts(charts)) p.set("charts", serializeCharts(charts));
      const qs = p.toString();
      window.history.replaceState(null, "", qs ? `${window.location.pathname}?${qs}` : window.location.pathname);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The chart list as the data sees it (chartsFetchSignature): the same object
  // across a rename, a y-axis or a style change, so the fetches, the global
  // stats and the per-source gating below don't rerun for an edit that changes
  // no data. Each fetch used to: a rename froze the name input as it committed.
  const fetchCharts = useStableBy(charts, chartsFetchSignature(charts));

  // Union of all selected metric IDs across charts; drives the per-hook
  // `enabled` flag so unused DBs are never loaded.
  const allMetrics = useMemo(() => {
    const set = new Set<string>();
    for (const c of fetchCharts) for (const id of c.metricIds) set.add(id);
    return Array.from(set)
      .map((id) => findMetric(id))
      .filter((m): m is CombinedMetric => !!m);
  }, [fetchCharts]);

  const needed = useMemo(() => {
    const s = new Set<MetricSource>();
    for (const m of allMetrics) s.add(m.source);
    return s;
  }, [allMetrics]);

  // Mount every source's hook (Rules of Hooks); each is inert until selected.
  // The daily-capable sources are usable at every grain (weekly sums their
  // days); SBU Alfa, Rubikon and Mediazona are monthly-only, and the
  // President's tally has no daily figure (weekly, and months built from its
  // weeks) — each appears in the picker only for a
  // chart of a grain it has.
  const sbs = useDatabaseSbs({ enabled: needed.has("sbs") });
  // Loaded when a unit metric is already selected (a shared link, a saved
  // chart) OR once someone opens a metric picker and could pick one. Not on
  // every homepage visit: this DB grows by ~2.6 MB a year and most visits
  // never touch a sub-unit.
  const [unitsRequested, setUnitsRequested] = useState(false);
  const sbsUnits = useDatabaseSbsUnits({
    enabled: needed.has("sbs-unit") || unitsRequested,
  });

  // The picker needs the unit list, and `makeUnitMetric` needs display names
  // for labels it may have to synthesise from a URL id alone. Both come from
  // the same query, which is inert until a unit metric is actually selected —
  // so the first unit metric has to be added by id (a shared link) or via the
  // group the picker renders once this resolves.
  const [sbsUnitList, setSbsUnitList] = useState<SbsUnit[]>([]);
  // On the hook's state, not the hook: it returns a new object every render,
  // so depending on that ran this after every render once the DB was ready —
  // a new list each time, so another render, without end. The page re-rendered
  // nonstop from the first picker opened.
  const { loadState: unitsLoadState, queryUnits } = sbsUnits;
  useEffect(() => {
    if (unitsLoadState !== "ready") return;
    const list = queryUnits();
    setSbsUnitList(list);
    setSbsUnitNames(list.map((u) => ({ slug: u.slug, name: sbsUnitLabel(u) })));
  }, [unitsLoadState, queryUnits]);
  const gsua = useDatabaseGsua({ enabled: needed.has("gsua") });
  // The GSUA coverage metrics' days (attributed / unattributed engagements):
  // settled ones from the app copy's daily tables, so a long window costs
  // about what a short one does.
  const { queryDirectionCoverageSpan, queryDirectionCoverageHistory } = gsua;
  const gsuaCoverageDaily = useCallback(
    (days: number, endDate?: string) => queryDirectionCoverageSpan(days, endDate, []),
    [queryDirectionCoverageSpan],
  );
  const ruLosses = useDatabaseRuLosses({ enabled: needed.has("ru-losses") });
  const uaLosses = useDatabaseUaLosses({ enabled: needed.has("ua-losses") });
  // Gated: an idle stub in builds without the dataset (src/sites/uaLossesRuMod).
  const uaLossesRuMod = useUaLossesRuModDb({ enabled: needed.has("ua-losses-ru-mod") });
  const ruMod = useDatabaseRuMod({ enabled: needed.has("ru-airdef-mod") });
  const ruAir = useDatabaseRuAirAttacks({ enabled: needed.has("ru-air-attacks") });
  const sbuAlfa = useDatabaseSbuAlfa({ enabled: needed.has("sbu-alfa") });
  const rubikon = useDatabaseRubikon({ enabled: needed.has("rubikon") });
  // Mediazona's two MetricSource values share one underlying DB hook.
  const mediazonaNeeded = needed.has("mediazona-roles") || needed.has("mediazona-estimate");
  const mediazona = useDatabaseMediazona({ enabled: mediazonaNeeded });
  const zelensky = useDatabaseZelenskyWeekly({ enabled: needed.has("zelensky") });

  // Per-chart series data — each chart has its own window so they can't share
  // a fetch. Keyed by chartUid → { metricId → points[] }.
  const [seriesByChart, setSeriesByChart] = useState<Record<string, Record<string, DailyDataPoint[]>>>({});
  // SBS vs the rest of GSUA, per chart that holds a listed pair (utils/correlation).
  const [correlationsByChart, setCorrelationsByChart] = useState<Record<string, Correlation[]>>({});
  const [globalStats, setGlobalStats] = useState<GlobalStatsBundle>({});

  // Holds the latest fetch-key string per chart so a stale promise can't write
  // over a newer result if the user toggles granularity mid-flight.
  const latestKeyRef = useRef<Record<string, string>>({});

  // Build a stable "fetch key" per chart that changes only when something that
  // affects the chart's series changes — granularity, window, end-date, and
  // its specific metric-id selection.
  const chartFetchKeys = useMemo(() => {
    const out: Record<string, { key: string; ids: string }> = {};
    for (const c of fetchCharts) {
      const ids = [...c.metricIds].sort().join(",");
      out[c.uid] = {
        key: `${c.granularity}|${c.window}|${selectedDate}|${ids}`,
        ids,
      };
    }
    return out;
  }, [fetchCharts, selectedDate]);

  // One fetch per chart. We do not batch across charts because their windows
  // can differ; the per-source `enabled` gating means the hook still loads
  // each DB at most once.
  useEffect(() => {
    // Settled, not ready: a source that failed to load answers its queries
    // with nothing, which is what its series should show. Waiting on "ready"
    // instead left every chart on the page empty whenever any one DB was
    // unreachable.
    const allSettled = [
      [needed.has("sbs"), sbs.loadState],
      [needed.has("gsua"), gsua.loadState],
      [needed.has("ru-losses"), ruLosses.loadState],
      [needed.has("ua-losses"), uaLosses.loadState],
      [needed.has("ua-losses-ru-mod"), uaLossesRuMod.loadState],
      [needed.has("ru-airdef-mod"), ruMod.loadState],
      [needed.has("ru-air-attacks"), ruAir.loadState],
      [needed.has("sbs-unit"), sbsUnits.loadState],
      [needed.has("sbu-alfa"), sbuAlfa.loadState],
      [needed.has("rubikon"), rubikon.loadState],
      [mediazonaNeeded, mediazona.loadState],
      [needed.has("zelensky"), zelensky.loadState],
    ].every(([n, s]) => !n || s === "ready" || s === "error");
    if (!allSettled) return;

    let cancelled = false;
    const liveUids = new Set(fetchCharts.map((c) => c.uid));

    // Drop entries for charts that no longer exist so memory doesn't grow.
    const prune = <T,>(prev: Record<string, T>) => {
      const next: typeof prev = {};
      let changed = false;
      for (const uid of Object.keys(prev)) {
        if (liveUids.has(uid)) next[uid] = prev[uid];
        else changed = true;
      }
      return changed ? next : prev;
    };
    setSeriesByChart(prune);
    setCorrelationsByChart(prune);

    for (const c of fetchCharts) {
      if (c.metricIds.length === 0) {
        latestKeyRef.current[c.uid] = chartFetchKeys[c.uid].key;
        continue;
      }
      const metrics = c.metricIds
        .map((id) => findMetric(id))
        .filter((m): m is CombinedMetric => !!m && m.views.includes(c.granularity));
      if (metrics.length === 0) continue;
      const key = chartFetchKeys[c.uid].key;
      latestKeyRef.current[c.uid] = key;
      const promise = c.granularity === "monthly"
        ? fetchCombinedMonthly(metrics, c.window as MonthOption, selectedDate || undefined, {
            sbs: needed.has("sbs") ? sbs.queryMonthly : undefined,
            sbsUnits: needed.has("sbs-unit") ? sbsUnits.queryMonthly : undefined,
            gsua: needed.has("gsua") ? gsua.queryMonthly : undefined,
            gsuaCoverage: needed.has("gsua") ? gsua.queryDirectionCoverageMonthly : undefined,
            ruLosses: needed.has("ru-losses") ? ruLosses.queryMonthly : undefined,
            uaLosses: needed.has("ua-losses") ? uaLosses.queryMonthly : undefined,
            uaLossesRuMod: needed.has("ua-losses-ru-mod") ? uaLossesRuMod.queryMonthly : undefined,
            ruMod: needed.has("ru-airdef-mod") ? ruMod.queryMonthly : undefined,
            ruAir: needed.has("ru-air-attacks") ? ruAir.queryMonthly : undefined,
            sbuAlfa: needed.has("sbu-alfa") ? sbuAlfa.queryCounters : undefined,
            rubikon: needed.has("rubikon") ? rubikon.queryCounters : undefined,
            mediazonaRoles: needed.has("mediazona-roles") ? mediazona.queryRolesMonthly : undefined,
            mediazonaEstimate: needed.has("mediazona-estimate") ? mediazona.queryEstimateMonthly : undefined,
            zelensky: needed.has("zelensky") ? zelensky.queryWeeks : undefined,
          })
        : c.granularity === "weekly"
        // Weekly: the daily queries over the window's whole weeks, summed per
        // week, plus the natively weekly tally. weeklyWindow floors the start
        // at the invasion's week, so "all" and a hand-edited `w99999` are
        // bounded the same way a daily window is.
        ? fetchCombinedWeekly(metrics, c.window as WeekOption, selectedDate || undefined, {
            sbs: needed.has("sbs") ? sbs.queryDaily : undefined,
            gsua: needed.has("gsua") ? gsua.queryDaily : undefined,
            gsuaCoverage: needed.has("gsua") ? gsuaCoverageDaily : undefined,
            ruLosses: needed.has("ru-losses") ? ruLosses.queryDaily : undefined,
            uaLosses: needed.has("ua-losses") ? uaLosses.queryDaily : undefined,
            uaLossesRuMod: needed.has("ua-losses-ru-mod") ? uaLossesRuMod.queryDaily : undefined,
            ruMod: needed.has("ru-airdef-mod") ? ruMod.queryDaily : undefined,
            ruAir: needed.has("ru-air-attacks") ? ruAir.queryDaily : undefined,
            zelensky: needed.has("zelensky") ? zelensky.queryWeeks : undefined,
          })
        // Bounded like every other window here: a hand-edited `d99999` in the
        // spec, or a Date moved back toward the floor, must not fetch and pad
        // a chart for every day before the war.
        : fetchCombinedDaily(metrics, clampDays(c.window as DayOption, resolvedEndDate(selectedDate)), selectedDate || undefined, {
            sbs: needed.has("sbs") ? sbs.queryDaily : undefined,
            gsua: needed.has("gsua") ? gsua.queryDaily : undefined,
            gsuaCoverage: needed.has("gsua") ? gsuaCoverageDaily : undefined,
            ruLosses: needed.has("ru-losses") ? ruLosses.queryDaily : undefined,
            uaLosses: needed.has("ua-losses") ? uaLosses.queryDaily : undefined,
            uaLossesRuMod: needed.has("ua-losses-ru-mod") ? uaLossesRuMod.queryDaily : undefined,
            ruMod: needed.has("ru-airdef-mod") ? ruMod.queryDaily : undefined,
            ruAir: needed.has("ru-air-attacks") ? ruAir.queryDaily : undefined,
          });
      // A listed SBS/GSUA pair on a weekly chart gets its r, from the pair's
      // DAILY rows over the same window: a summed week no longer shows which
      // of its days SBS has no figure for.
      const pairs = c.granularity === "weekly" ? pairsOnChart(metrics.map((m) => m.id)) : [];
      const corrPromise: Promise<Correlation[]> = pairs.length === 0
        ? Promise.resolve([])
        : fetchCombinedDaily(
            [...new Set(pairs.flatMap((p) => [p.part, p.whole]))].map((id) => findMetric(id)!),
            weeklyWindow(resolvedEndDate(selectedDate), c.window as WeekOption).days,
            selectedDate || undefined,
            { sbs: sbs.queryDaily, ruLosses: ruLosses.queryDaily },
          ).then((daily) => pairs.map((p) => pairCorrelation(p, daily[p.part] ?? [], daily[p.whole] ?? [])));
      Promise.all([promise, corrPromise]).then(([data, correlations]) => {
        if (cancelled) return;
        if (latestKeyRef.current[c.uid] !== key) return;
        setSeriesByChart((prev) => ({ ...prev, [c.uid]: data }));
        setCorrelationsByChart((prev) => ({ ...prev, [c.uid]: correlations }));
      });
    }
    return () => { cancelled = true; };
  }, [fetchCharts, chartFetchKeys, selectedDate, needed, mediazonaNeeded,
      sbs.loadState, sbs.queryDaily, sbs.queryMonthly,
      sbsUnits.loadState, sbsUnits.queryMonthly,
      gsua.loadState, gsua.queryDaily, gsua.queryMonthly, gsua.queryDirectionCoverageMonthly, gsuaCoverageDaily,
      ruLosses.loadState, ruLosses.queryDaily, ruLosses.queryMonthly,
      uaLosses.loadState, uaLosses.queryDaily, uaLosses.queryMonthly,
      uaLossesRuMod.loadState, uaLossesRuMod.queryDaily, uaLossesRuMod.queryMonthly,
      ruMod.loadState, ruMod.queryDaily, ruMod.queryMonthly,
      ruAir.loadState, ruAir.queryDaily, ruAir.queryMonthly,
      sbuAlfa.loadState, sbuAlfa.queryCounters,
      rubikon.loadState, rubikon.queryCounters,
      mediazona.loadState, mediazona.queryRolesMonthly, mediazona.queryEstimateMonthly,
      zelensky.loadState, zelensky.queryWeeks]);

  // The sources whose whole-dataset stats a chart would actually read: daily
  // charts only (the bundle is per single day — the wrong scale for a week or a
  // month), and only under the "All data" stat scope, which isn't the default.
  // Fetched otherwise, they were a whole-history read per source on every
  // visit — over httpvfs, for GSUA, ~110 pages — for numbers nothing showed.
  const statsSources = useMemo(() => {
    const s = new Set<MetricSource>();
    if (scope !== "all") return s;
    for (const c of fetchCharts) {
      if (c.granularity !== "daily") continue;
      for (const id of c.metricIds) {
        const m = findMetric(id);
        if (m) s.add(m.source);
      }
    }
    return s;
  }, [fetchCharts, scope]);
  // …and of those, whether one is a GSUA coverage metric, whose stats are a
  // read of their own.
  const coverageStatsWanted = useMemo(() => scope === "all" && fetchCharts.some((c) =>
    c.granularity === "daily" && c.metricIds.some((id) => {
      const m = findMetric(id);
      return m?.source === "gsua" && isGsuaCoverageKey(m.key);
    })), [fetchCharts, scope]);

  // Refetch whole-dataset stats whenever the set of sources they're read for
  // grows. The bundle is keyed by source so adding a metric from an
  // already-loaded source doesn't refetch.
  useEffect(() => {
    const want = (src: MetricSource) => statsSources.has(src);
    const sourcesReady: Record<MetricSource, boolean> = {
      "sbs": want("sbs") && sbs.loadState === "ready",
      "gsua": want("gsua") && gsua.loadState === "ready",
      "ru-losses": want("ru-losses") && ruLosses.loadState === "ready",
      "ua-losses": want("ua-losses") && uaLosses.loadState === "ready",
      "ua-losses-ru-mod": want("ua-losses-ru-mod") && uaLossesRuMod.loadState === "ready",
      "ru-airdef-mod": want("ru-airdef-mod") && ruMod.loadState === "ready",
      "ru-air-attacks": want("ru-air-attacks") && ruAir.loadState === "ready",
      // Monthly-only sources; the daily global-stats bundle doesn't carry
      // them. Their charts fall back to window stats either way.
      "sbs-unit": false,
      "sbu-alfa": false,
      "rubikon": false,
      "mediazona-roles": false,
      "mediazona-estimate": false,
      "zelensky": false,
    };
    const readySet = new Set<MetricSource>(
      (Object.keys(sourcesReady) as MetricSource[]).filter((k) => sourcesReady[k]),
    );
    if (readySet.size === 0) return;
    let cancelled = false;
    fetchCombinedGlobalStats(readySet, {
      sbs: sourcesReady.sbs ? sbs.queryGlobalStats : undefined,
      gsua: sourcesReady.gsua ? gsua.queryGlobalStats : undefined,
      gsuaCoverage: sourcesReady.gsua && coverageStatsWanted
        ? async () => coverageStats(await queryDirectionCoverageHistory())
        : undefined,
      ruLosses: sourcesReady["ru-losses"] ? ruLosses.queryGlobalStats : undefined,
      uaLosses: sourcesReady["ua-losses"] ? uaLosses.queryGlobalStats : undefined,
      uaLossesRuMod: sourcesReady["ua-losses-ru-mod"] ? uaLossesRuMod.queryGlobalStats : undefined,
      ruMod: sourcesReady["ru-airdef-mod"] ? ruMod.queryGlobalStats : undefined,
      ruAir: sourcesReady["ru-air-attacks"] ? ruAir.queryGlobalStats : undefined,
    }).then((bundle) => {
      if (!cancelled) setGlobalStats((prev) => ({ ...prev, ...bundle }));
    });
    return () => { cancelled = true; };
  }, [statsSources, coverageStatsWanted, queryDirectionCoverageHistory, sbs.loadState, sbs.queryGlobalStats, gsua.loadState, gsua.queryGlobalStats, ruLosses.loadState, ruLosses.queryGlobalStats, uaLosses.loadState, uaLosses.queryGlobalStats, uaLossesRuMod.loadState, uaLossesRuMod.queryGlobalStats, ruMod.loadState, ruMod.queryGlobalStats, ruAir.loadState, ruAir.queryGlobalStats]);

  // Single chart-config mutator. Persists to URL, omitting the `charts=` param
  // when the chart list matches the curated JSON defaults so "/" stays clean.
  const updateCharts = (next: ChartConfig[]) => {
    setCharts(next);
    setUrlParams({ charts: isDefaultCharts(next) ? "" : serializeCharts(next) });
  };

  const updateDate = (d: string) => { setSelectedDate(d); setUrlParams({ date: d }); };
  const updateYMode = (m: YAxisMode) => {
    setYMode(m);
    // Linear is the default — keep the URL clean.
    setUrlParams({ y: m === "linear" ? "" : m });
  };
  const updateCumulative = (c: boolean) => {
    setCumulative(c);
    setUrlParams({ cum: c ? "1" : "" });
  };

  const updateChart = (uid: string, patch: Partial<ChartConfig>) => {
    updateCharts(charts.map((c) => (c.uid === uid ? { ...c, ...patch } : c)));
  };

  // Granularity changes reset the window to the new granularity's default and
  // drop any selected metrics that don't support the new granularity. The
  // caller sees only a granularity prop change — the dropped-metrics side
  // effect is signalled via the inline notice in ChartCard.
  const changeChartGranularity = (uid: string, g: ChartGranularity) => {
    updateCharts(charts.map((c) => {
      if (c.uid !== uid) return c;
      if (c.granularity === g) return c;
      const keptIds = c.metricIds.filter((id) => {
        const m = findMetric(id);
        return m != null && m.views.includes(g);
      });
      return {
        ...c,
        granularity: g,
        window: defaultWindowFor(g),
        metricIds: keptIds,
      };
    }));
  };

  const removeChart = (uid: string) => {
    const next = charts.filter((c) => c.uid !== uid);
    // Never end up with zero charts — re-seed with a fresh empty one.
    updateCharts(next.length > 0 ? next : [{
      uid: newChartUid(),
      name: defaultChartName(1),
      granularity: "daily",
      window: DEFAULT_DAYS,
      metricIds: [],
    }]);
  };
  const addChart = () => {
    updateCharts([...charts, {
      uid: newChartUid(),
      name: defaultChartName(charts.length + 1),
      granularity: "daily",
      window: DEFAULT_DAYS,
      metricIds: [],
    }]);
  };

  const maxSelectableDate = new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Kyiv" });
  const shiftSelectedDate = (delta: number) => {
    const base = selectedDate || maxSelectableDate;
    const d = new Date(base + "T12:00:00");
    d.setDate(d.getDate() + delta);
    const next = d.toISOString().slice(0, 10);
    if (next > maxSelectableDate || next < WINDOW_FLOOR) return;
    updateDate(next);
  };
  const canGoNext = selectedDate !== "" && selectedDate < maxSelectableDate;
  // "live" sits at today, so there is always a day behind it.
  const canGoPrev = selectedDate === "" || selectedDate > WINDOW_FLOOR;

  const loadingSources = useMemo(() => {
    const states: Array<[string, string, boolean]> = [
      ["sbs", sbs.loadState, needed.has("sbs")],
      ["gsua", gsua.loadState, needed.has("gsua")],
      ["ru-losses", ruLosses.loadState, needed.has("ru-losses")],
      ["ua-losses", uaLosses.loadState, needed.has("ua-losses")],
      ["ua-losses-ru-mod", uaLossesRuMod.loadState, needed.has("ua-losses-ru-mod")],
      ["ru-airdef-mod", ruMod.loadState, needed.has("ru-airdef-mod")],
      ["ru-air-attacks", ruAir.loadState, needed.has("ru-air-attacks")],
      ["sbu-alfa", sbuAlfa.loadState, needed.has("sbu-alfa")],
      ["rubikon", rubikon.loadState, needed.has("rubikon")],
      // Both Mediazona sources share one underlying DB hook — collapse to a
      // single "mediazona" label so we don't double-report.
      ["mediazona", mediazona.loadState, mediazonaNeeded],
    ];
    return states.filter(([, st, isNeeded]) => isNeeded && st === "loading").map(([s]) => s);
  }, [needed, mediazonaNeeded, sbs.loadState, gsua.loadState, ruLosses.loadState, uaLosses.loadState, uaLossesRuMod.loadState, ruMod.loadState, ruAir.loadState, sbuAlfa.loadState, rubikon.loadState, mediazona.loadState]);

  // Cross-source refresh state for the header indicator. Each underlying hook
  // has its own auto-refresh cadence, so a single combined countdown would be
  // misleading — we render the indicator in manual-only mode (no intervalMs).
  // `lastRefreshed` is the OLDEST timestamp across the needed sources (the
  // freshness floor: "all your data is at least this fresh"); `isLoading` is
  // any needed source still mid-fetch; `refresh()` fans out to every needed
  // source. Sources not currently needed by any chart are excluded so a
  // refresh doesn't fetch databases we aren't using.
  const sourceHandles = useMemo(() => ([
    { needed: needed.has("sbs"),               h: sbs       },
    { needed: needed.has("gsua"),              h: gsua      },
    { needed: needed.has("ru-losses"),         h: ruLosses  },
    { needed: needed.has("ua-losses"),         h: uaLosses  },
    { needed: needed.has("ua-losses-ru-mod"),  h: uaLossesRuMod },
    { needed: needed.has("ru-airdef-mod"),     h: ruMod     },
    { needed: needed.has("ru-air-attacks"),    h: ruAir     },
    { needed: needed.has("sbs-unit"),          h: sbsUnits  },
    { needed: needed.has("sbu-alfa"),          h: sbuAlfa   },
    { needed: needed.has("rubikon"),           h: rubikon   },
    { needed: mediazonaNeeded,                 h: mediazona },
  ]), [needed, mediazonaNeeded, sbs, sbsUnits, gsua, ruLosses, uaLosses, uaLossesRuMod, ruMod, ruAir, sbuAlfa, rubikon, mediazona]);

  const refreshAggregated = useMemo(() => {
    const active = sourceHandles.filter((s) => s.needed);
    const stamps = active
      .map((s) => s.h.lastRefreshed)
      .filter((d): d is Date => d instanceof Date);
    return {
      lastRefreshed: stamps.length
        ? new Date(Math.min(...stamps.map((d) => d.getTime())))
        : null,
      isLoading: active.some((s) => s.h.loadState === "loading"),
      refreshCount: active.reduce((acc, s) => acc + s.h.refreshCount, 0),
      onRefresh: () => active.forEach((s) => s.h.refresh()),
    };
  }, [sourceHandles]);

  return (
    <>
      <AppHeader sticky={false}>
        <AppHeaderGroup>
          {/* No home link: this is home. */}
          <Brand />
          <SitePicker value={null} onChange={onGoToSite} />
        </AppHeaderGroup>
        <AppHeaderGroup>
          <RefreshIndicator
            lastRefreshed={refreshAggregated.lastRefreshed}
            refreshCount={refreshAggregated.refreshCount}
            onRefresh={refreshAggregated.onRefresh}
            isLoading={refreshAggregated.isLoading}
          />
          <ThemeToggle />
        </AppHeaderGroup>
      </AppHeader>

      <main style={{ maxWidth: 1400, margin: "0 auto", padding: "32px 20px 64px" }}>
        <div style={{ marginBottom: 24 }}>
          <h1 style={{ fontFamily: FONTS.display, fontWeight: 700, fontSize: 26, color: t.text, margin: 0 }}>
            Russia-Ukraine War Statistics
          </h1>
          <p style={{ fontFamily: FONTS.mono, fontSize: 11, color: t.textMuted, marginTop: 6, maxWidth: 720 }}>
            {showingDefaults && "Currently showing the default charts. "}Pick any combination of metrics across the data sources. Each chart has its own granularity and time window — switch a chart to Weekly to set daily sources against the President's weekly strike tally, or to Monthly for longer trends.
          </p>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap", marginBottom: 20 }}>
          <DateNav label="Date" value={selectedDate} min={WINDOW_FLOOR} max={maxSelectableDate} onChange={updateDate} onShift={shiftSelectedDate} canGoNext={canGoNext} canGoPrev={canGoPrev} />
          <StatScopeToggle />
          <select
            value={yMode}
            onChange={(e) => updateYMode(e.target.value as YAxisMode)}
            title="Default Y-axis transform (applied to charts left on “default”)"
            className="ctl"
          >
            <option value="linear">Y default: linear</option>
            <option value="log">Y default: log</option>
            <option value="normalized">Y default: normalized (0–100%)</option>
          </select>
          <select
            value={cumulative ? "cumulative" : "per-period"}
            onChange={(e) => updateCumulative(e.target.value === "cumulative")}
            title="Values for each period (day or month) vs running cumulative sum within the chart's window"
            className="ctl"
          >
            <option value="per-period">Display: per-period</option>
            <option value="cumulative">Display: cumulative</option>
          </select>
          {loadingSources.length > 0 && (
            <span style={{ fontFamily: FONTS.mono, fontSize: 11, color: t.textMuted }}>
              Loading: {loadingSources.join(", ")}…
            </span>
          )}
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
          {charts.map((c, i) => (
            <ChartCard
              key={c.uid}
              config={c}
              isOnlyChart={charts.length === 1}
              indexLabel={`Chart ${i + 1} of ${charts.length}`}
              yMode={yMode}
              cumulative={cumulative}
              seriesData={seriesByChart[c.uid] ?? {}}
              correlations={correlationsByChart[c.uid] ?? []}
              globalStats={globalStats}
              sbsUnits={sbsUnitList}
              endDate={selectedDate || maxSelectableDate}
              onPickerOpen={() => setUnitsRequested(true)}
              onRename={(name) => updateChart(c.uid, { name })}
              onMetricsChange={(metricIds) => updateChart(c.uid, { metricIds })}
              onGranularityChange={(g) => changeChartGranularity(c.uid, g)}
              onWindowChange={(w) => updateChart(c.uid, { window: w })}
              onYModeChange={(y) => updateChart(c.uid, { yMode: y })}
              onStyleChange={(st) => updateChart(c.uid, { style: st })}
              onRemove={() => removeChart(c.uid)}
            />
          ))}
          <div>
            {/* Dashed like the site-leaving nav button, for the same reason: it
                isn't one of the page's modes, it's the slot after the last one.
                Sized up from the control baseline because it spans the column. */}
            <button
              onClick={addChart}
              className="ctl ctl-dashed"
              style={{ width: "100%", padding: "10px 16px", fontSize: 12, borderRadius: 6 }}
            >
              + Add chart
            </button>
          </div>
        </div>
      </main>
    </>
  );
}

interface ChartCardProps {
  config: ChartConfig;
  isOnlyChart: boolean;
  indexLabel: string;
  yMode: YAxisMode;
  cumulative: boolean;
  seriesData: Record<string, DailyDataPoint[]>;
  correlations: Correlation[];
  globalStats: GlobalStatsBundle;
  sbsUnits: SbsUnit[];
  endDate: string;
  onPickerOpen: () => void;
  onRename: (name: string) => void;
  onMetricsChange: (ids: string[]) => void;
  onGranularityChange: (g: ChartGranularity) => void;
  onWindowChange: (w: DayOption | MonthOption) => void;
  onYModeChange: (y: YAxisMode | undefined) => void;
  // undefined = lines (the default, kept out of the URL).
  onStyleChange: (s: ChartStyle | undefined) => void;
  onRemove: () => void;
}

// Window-relative running sum. Each point's value becomes the cumulative
// total up to and including that point. Internal nulls don't add but keep
// the prior running total (so a single missing day doesn't open a gap);
// trailing nulls (padded to extend the axis to the chart's end) become null
// so the line stops where real data stops instead of extending flat to today.
function toCumulative(points: DailyDataPoint[]): DailyDataPoint[] {
  let lastReal = -1;
  for (let i = points.length - 1; i >= 0; i--) {
    if (typeof points[i].value === "number") { lastReal = i; break; }
  }
  let sum = 0;
  return points.map((p, i) => {
    if (typeof p.value === "number") sum += p.value;
    return { ...p, value: i > lastReal ? null : sum };
  });
}

function ChartCard({
  config, isOnlyChart, indexLabel, yMode, cumulative, seriesData, correlations, globalStats, sbsUnits, endDate,
  onPickerOpen,
  onRename, onMetricsChange, onGranularityChange, onWindowChange, onYModeChange, onStyleChange, onRemove,
}: ChartCardProps) {
  const { theme: t } = useTheme();
  // Per-chart override wins over the homepage-global yMode.
  const effectiveYMode = config.yMode ?? yMode;

  // Local buffer for the chart-name input. Typing only updates this; the
  // upstream commit (which triggers a re-render of the chart + a URL write)
  // happens on blur, Enter, or after a short idle. Keeps the input snappy
  // even when the chart underneath is heavy.
  const [draftName, setDraftName] = useState(config.name);
  useEffect(() => { setDraftName(config.name); }, [config.name]);
  const commitName = useCallback(() => {
    if (draftName !== config.name) onRename(draftName);
  }, [draftName, config.name, onRename]);
  useEffect(() => {
    if (draftName === config.name) return;
    const tid = setTimeout(commitName, 400);
    return () => clearTimeout(tid);
  }, [draftName, config.name, commitName]);

  // Watch granularity changes so we can flash an inline notice when switching
  // to a granularity that dropped some previously-selected metrics. Tracks
  // the prior granularity + selection length to detect the change.
  const prevGranRef = useRef<ChartGranularity>(config.granularity);
  const prevIdsRef = useRef<string[]>(config.metricIds);
  const [droppedNotice, setDroppedNotice] = useState<number>(0);
  useEffect(() => {
    if (prevGranRef.current !== config.granularity) {
      const dropped = prevIdsRef.current.filter((id) => !config.metricIds.includes(id)).length;
      if (dropped > 0) setDroppedNotice(dropped);
      // Clear the notice after a few seconds.
      const tid = setTimeout(() => setDroppedNotice(0), 5000);
      prevGranRef.current = config.granularity;
      prevIdsRef.current = config.metricIds;
      return () => clearTimeout(tid);
    }
    prevIdsRef.current = config.metricIds;
  }, [config.granularity, config.metricIds]);

  const metrics = useMemo(
    () => config.metricIds.map((id) => findMetric(id)).filter((m): m is CombinedMetric => !!m),
    [config.metricIds]
  );
  const series: LineSeries[] = useMemo(() => {
    return metrics.map((m, i) => {
      // Whole-dataset stats only matter for daily charts: the bundle is
      // computed over single days, so its MAX/MED would be the wrong scale for
      // a week or a month. Those charts fall back to window stats.
      const stat = config.granularity === "daily" ? statsForMetric(m, globalStats) : null;
      const raw = seriesData[m.id] ?? [];
      const data = cumulative ? toCumulative(raw) : raw;
      return {
        key: m.id,
        label: m.label,
        color: qualitativeColor(i),
        data,
        globalMax: stat?.max,
        globalMedian: stat?.median,
        globalTotal: stat?.total,
      };
    });
  }, [metrics, seriesData, globalStats, cumulative, config.granularity]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <span style={{ fontFamily: FONTS.mono, fontSize: 10, color: t.textMuted, letterSpacing: "0.05em" }}>
          {indexLabel}
        </span>
        <input
          value={draftName}
          onChange={(e) => setDraftName(e.target.value)}
          onBlur={commitName}
          onKeyDown={(e) => {
            if (e.key === "Enter") { e.currentTarget.blur(); }
            else if (e.key === "Escape") { setDraftName(config.name); e.currentTarget.blur(); }
          }}
          placeholder="Chart name"
          className="ctl"
          style={{ minWidth: 220, cursor: "text" }}
        />
        <select
          value={config.granularity}
          onChange={(e) => onGranularityChange(e.target.value as ChartGranularity)}
          title="Time granularity for this chart"
          className="ctl"
        >
          <option value="daily">Daily</option>
          <option value="weekly">Weekly</option>
          <option value="monthly">Monthly</option>
        </select>
        {config.granularity === "weekly" ? (
          <MonthRangeSelect
            options={WEEK_OPTIONS}
            value={config.window as WeekOption}
            onChange={(w) => onWindowChange(w)}
            unit="weeks"
          />
        ) : config.granularity === "monthly" ? (
          <MonthRangeSelect
            options={MONTH_OPTIONS}
            value={config.window as MonthOption}
            onChange={(w) => onWindowChange(w)}
          />
        ) : (
          <DayRangeSelect
            options={DAY_OPTIONS}
            value={clampDays(config.window as DayOption, endDate) as DayOption}
            onChange={(w) => onWindowChange(w)}
            endDate={endDate}
          />
        )}
        <select
          value={config.yMode ?? "inherit"}
          onChange={(e) => {
            const v = e.target.value;
            onYModeChange(v === "inherit" ? undefined : (v as YAxisMode));
          }}
          title="Y-axis transform for this chart (overrides the global default)"
          className="ctl"
        >
          <option value="inherit">Y: default</option>
          <option value="linear">Y: linear</option>
          <option value="log">Y: log</option>
          <option value="normalized">Y: normalized</option>
        </select>
        <select
          value={config.style ?? "line"}
          onChange={(e) => onStyleChange(e.target.value === "bar" ? "bar" : undefined)}
          title="Draw this chart's series as lines or as bars"
          className="ctl"
        >
          <option value="line">Lines</option>
          <option value="bar">Bars</option>
        </select>
        <MetricPicker
          selected={config.metricIds}
          onChange={onMetricsChange}
          view={config.granularity}
          units={sbsUnits}
          onOpen={onPickerOpen}
        />
        <button
          onClick={() => {
            const msg = isOnlyChart
              ? `Reset "${config.name}" to an empty default chart?`
              : `Remove "${config.name}"?`;
            if (window.confirm(msg)) onRemove();
          }}
          title={isOnlyChart ? "Reset this chart" : "Remove this chart"}
          className="ctl"
        >
          {isOnlyChart ? "Reset" : "× Remove"}
        </button>
      </div>
      {droppedNotice > 0 && (
        <div style={{ fontFamily: FONTS.mono, fontSize: 11, color: t.textMuted }}>
          {droppedNotice} metric{droppedNotice === 1 ? "" : "s"} dropped — not available in {config.granularity} granularity.
        </div>
      )}
      {metrics.length === 0 ? (
        <div
          style={{
            padding: 32,
            border: `1px dashed ${t.border}`,
            borderRadius: 8,
            fontFamily: FONTS.mono,
            fontSize: 12,
            color: t.textMuted,
            textAlign: "center",
          }}
        >
          No metrics selected. Use <strong style={{ color: t.text }}>+ add metric</strong> above to start this chart.
        </div>
      ) : (
        <DailyMultiLineChart
          title={config.name}
          series={series}
          wfull
          yMode={effectiveYMode}
          cumulative={cumulative}
          granularity={config.granularity}
          style={config.style ?? "line"}
        />
      )}
      {metrics.length > 0 && correlations.map((corr) => (
        <div
          key={corr.pair.part}
          data-testid="pair-correlation"
          title={CORRELATION_HELP}
          style={{ fontFamily: FONTS.mono, fontSize: 11, color: t.textMuted, cursor: "help" }}
        >
          {correlationText(corr)}
        </div>
      ))}
    </div>
  );
}
