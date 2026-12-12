import { useEffect, useMemo, useState } from "react";
import { useSbuAlfaDatabaseContext } from "@/context/databases";
import { useTheme } from "@/hooks/useTheme";
import { useMonthlyMonthRange } from "@/hooks/useMonthlyMonthRange";
import { MonthlyBarChart } from "@/components/MonthlyBarChart";
import { monthlySourcesByPeriod } from "@/utils/sources";
import { TargetsStackedChart, type TargetsStackPoint } from "@/components/TargetsStackedChart";
import { MonthWindowControls } from "@/components/MonthWindowControls";
import { PageScaffold } from "@/components/PageScaffold";
import { MoreControls } from "@/components/MoreControls";
import { StatScopeToggle } from "@/components/StatScopeToggle";
import { extendMonthsTo } from "@/utils/padTrailing";
import { maxMedian } from "@/utils/windowStats";
import {
  SBU_ALFA_CATEGORY_KEYS,
  SBU_ALFA_CATEGORY_LABELS,
  type MonthlyDataPoint,
  type SbuAlfaCategoryKey,
  type SbuAlfaCounterRow,
  siteTitle,
} from "@/types";
import { FONTS } from "@/theme";
import { BarOrderSelect } from "@/components/BarOrderSelect";
import { useBarOrder } from "@/hooks/useBarOrder";
import { rankingOf } from "@/utils/barOrder";

interface Props {
  refreshKey?: number;
}

// Counter rows → one MonthlyDataPoint per period present, in ascending order.
// The bound qualifier becomes a chart tooltip "note" so the reader sees that
// "понад 8 000" means the value is a floor ("≥") rather than a precise count.
function toDataset(
  rows: SbuAlfaCounterRow[],
  category: SbuAlfaCategoryKey,
  periods: string[]
): MonthlyDataPoint[] {
  const byPeriod = new Map(rows.filter((r) => r.category === category).map((r) => [r.period, r]));
  return periods.map((period) => {
    const r = byPeriod.get(period);
    const value = r ? r.value : null;
    let note: string | undefined;
    if (r) {
      // The radar counter's phrasing shifted in June 2026: earlier months
      // reported bare "N РЛС"; from June the SBU bundles electronic warfare
      // into the same counter ("N засоби РЛС та РЕБ"). Values stay in the
      // same low-tens range so we keep them under the same `radar` key for
      // continuity — but flag it so the bar draws its dashed-outline marker
      // and the tooltip is explicit about the widened scope.
      if (r.category === "radar" && r.raw_label?.includes("РЕБ")) {
        note = `Includes EW ("РЕБ" / electronic warfare) from this month onwards — earlier months' radar counter is bare РЛС. Source phrasing: "${r.raw_label}"`;
      } else if (r.derived) {
        note = r.derivation_note ?? "Derived from other counters (not stated by SBU).";
      } else if (r.bound === "at_least") {
        note = `Self-reported floor ("over" / "at least") — actual may be higher. Source phrasing: "${r.raw_label ?? ""}"`;
      } else if (r.bound === "approx") {
        note = `Approximate ("almost" / "about"). Source phrasing: "${r.raw_label ?? ""}"`;
      } else if (r.bound === "up_to") {
        note = `Ceiling ("до" / "up to"). Source phrasing: "${r.raw_label ?? ""}"`;
      }
    }
    return { date: period, value, note };
  });
}

export function SbuAlfaMonthlyPage({ refreshKey }: Props) {
  const { theme: t } = useTheme();
  const { loadState, error, queryCounters, queryDataWindow } = useSbuAlfaDatabaseContext();
  const dataWindow = useMemo(() => queryDataWindow(), [queryDataWindow]);
  const [rows, setRows] = useState<SbuAlfaCounterRow[]>([]);
  const [hasData, setHasData] = useState(false);

  useEffect(() => {
    if (loadState === "ready") {
      setRows(queryCounters());
      setHasData(true);
    }
  }, [loadState, queryCounters, refreshKey]);

  // Distinct periods (months) in ascending order — drives the x-axis of every
  // chart so months align even when categories are sparse (e.g. air_defense
  // missing in March).
  const allPeriods = useMemo(() => {
    const set = new Set(rows.map((r) => r.period));
    return Array.from(set).sort();
  }, [rows]);

  // Time-window picker. The hook auto-hides when there are ≤12 periods, so this
  // is a no-op today (3 months) and the picker appears automatically once SBU
  // has published 13+ monthly recaps.
  const yr = useMonthlyMonthRange({ count: allPeriods.length, first: allPeriods[0] ?? "" });
  const [order, setOrder] = useBarOrder();
  const ranking = rankingOf(order, extendMonthsTo(yr.slice(allPeriods), yr.endMonth).length);
  const periods = useMemo(
    () => extendMonthsTo(yr.view(allPeriods, order), yr.endMonth),
    [allPeriods, yr, order],
  );
  const visibleRows = useMemo(() => {
    if (yr.hidden) return rows;
    const keep = new Set(periods);
    return rows.filter((r) => keep.has(r.period));
  }, [rows, periods, yr.hidden]);

  // Only render charts for categories that have at least one observation in the
  // visible window — skip the empty ones so the page isn't cluttered with blank
  // cards. The three targets_* categories are folded into one stacked chart
  // below, so exclude them from the per-category grid.
  const presentCategories = useMemo(() => {
    const seen = new Set(visibleRows.map((r) => r.category));
    return SBU_ALFA_CATEGORY_KEYS.filter(
      (k) => seen.has(k)
        && k !== "targets_total" && k !== "targets_destroyed" && k !== "targets_damaged"
        && k !== "targets_enumerated"   // our roll-up of the rest; charted above
    );
  }, [visibleRows]);

  // Build the destroyed/damaged stack. `total` is included for the tooltip;
  // by SBU's own phrasing total = destroyed + damaged, so the bar height also
  // shows the total.
  const targetsStack: TargetsStackPoint[] = useMemo(() => {
    const get = (period: string, cat: SbuAlfaCategoryKey): number | null => {
      const r = visibleRows.find((x) => x.period === period && x.category === cat);
      return r ? r.value : null;
    };
    return periods.map((period) => ({
      date: period,
      destroyed: get(period, "targets_destroyed"),
      damaged: get(period, "targets_damaged"),
      total: get(period, "targets_total"),
    }));
  }, [visibleRows, periods]);
  const hasTargetsData = targetsStack.some((p) => p.destroyed != null || p.damaged != null);
  const hasEnumeratedTargets = visibleRows.some((r) => r.category === "targets_enumerated");

  // Whole-dataset stats per category, from the un-sliced `rows` so the "all"
  // stat scope reflects every published month — not just the picker window.
  const allStats = useMemo(() => {
    const out: Record<string, { max: number; median: number; total: number }> = {};
    for (const k of SBU_ALFA_CATEGORY_KEYS) {
      out[k] = maxMedian(
        rows.filter((r) => r.category === k).map((r) => r.value),
      );
    }
    return out;
  }, [rows]);

  // Source list for the disclosures panel — one entry per published recap,
  // linking back to the SBU article it was parsed from. Derived from the
  // counter rows (each carries its source url + publish date); every recap has
  // counters, so this covers them all.
  const reports = useMemo(() => {
    const byPeriod = new Map<string, { period: string; published_at: string | null; url: string }>();
    for (const r of rows) {
      if (!byPeriod.has(r.period)) {
        byPeriod.set(r.period, { period: r.period, published_at: r.published_at, url: r.url });
      }
    }
    return Array.from(byPeriod.values()).sort((a, b) => a.period.localeCompare(b.period));
  }, [rows]);
  // The same recaps as the sheet's link for their month (utils/sources).
  const sources = useMemo(
    () => monthlySourcesByPeriod(reports.map((r) => ({ period: r.period, url: r.url, publishedOn: r.published_at })), "Europe/Kyiv", "Kyiv"),
    [reports],
  );

  return (
    <PageScaffold
      title={siteTitle("sbu-alfa", "Monthly")}
      descriptionStyle={{ maxWidth: 900, lineHeight: 1.55 }}
      description={<>
        Targets the Centre of Special Operations «А» (SBU «Альфа») reports having struck each month, from
        SBU's monthly recap — published as a
        {" "}
        <a href="https://ssu.gov.ua/novyny/" rel="nofollow external">press release</a>
        {" "}
        and on its
        {" "}
        <a href="https://t.me/SBUkr" rel="nofollow external">Telegram channel</a>.
        {" "}
        Personnel casualties are a rounded, qualified figure — "понад N" ("over") or "майже N" ("almost"); the tooltip
        quotes the phrasing. All other counters are bare numbers.
        {" "}
        The first chart is <strong>ours, not SBU's</strong>: every listed category summed together,
        personnel included. A lower bound — the equipment list is introduced with "серед" ("among")
        the objects hit. Not comparable with SBU's own "інших цілей" ("other targets") total, which
        leaves personnel out.
      </>}
      dataWindow={dataWindow.minPeriod && dataWindow.maxPeriod ? (
        <details style={{ fontFamily: FONTS.mono, fontSize: 11, color: t.textMuted, marginTop: 6 }}>
          <summary style={{ cursor: "pointer", listStyle: "revert" }}>
            Data Availability: {dataWindow.minPeriod} – {dataWindow.maxPeriod} · {allPeriods.length} recap{allPeriods.length === 1 ? "" : "s"}
          </summary>
          <ol style={{ listStyle: "none", padding: 0, margin: "8px 0 0", display: "flex", flexDirection: "column", gap: 6 }}>
            {reports.map((r, i) => (
              <li key={r.period} style={{ display: "flex", gap: 10, alignItems: "baseline" }}>
                <span style={{ color: t.textFaint, minWidth: 24 }}>[{i + 1}]</span>
                <span style={{ color: t.text, minWidth: 70 }}>{r.period}</span>
                <span style={{ flex: 1 }}>
                  {/^https?:\/\/t\.me\//.test(r.url) ? "SBU Telegram post" : "SBU press release"}
                  {r.published_at && <span style={{ color: t.textFaint }}> · published {r.published_at}</span>}
                  {" · "}
                  <a
                    href={r.url}
                    target="_blank"
                    rel="noopener noreferrer nofollow"
                    style={{ color: t.primary, textDecoration: "underline" }}
                  >
                    source ↗
                  </a>
                </span>
              </li>
            ))}
          </ol>
        </details>
      ) : undefined}
      // No window picker → no scope toggle either; see StatScopeToggle.
      controls={yr.hidden ? undefined : (
        <>
          <MonthWindowControls yr={yr} min={allPeriods[0] ?? ""} />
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
      loadingMessage="Loading SBU Alfa database…"
      gridChildren={<>
        {hasEnumeratedTargets && (
          <MonthlyBarChart
            key="targets_enumerated"
            title={SBU_ALFA_CATEGORY_LABELS.targets_enumerated}
            data={toDataset(visibleRows, "targets_enumerated", periods)}
            wfull
            globalMax={allStats.targets_enumerated?.max ?? 0}
            globalMedian={allStats.targets_enumerated?.median ?? 0}
            globalTotal={allStats.targets_enumerated?.total ?? 0}
            sourcesByDate={sources}
          />
        )}
        {presentCategories.map((k) => (
          <MonthlyBarChart
            key={k}
            title={SBU_ALFA_CATEGORY_LABELS[k]}
            data={toDataset(visibleRows, k, periods)}
            wfull={false}
            globalMax={allStats[k]?.max ?? 0}
            globalMedian={allStats[k]?.median ?? 0}
            globalTotal={allStats[k]?.total ?? 0}
            sourcesByDate={sources}
          />
        ))}
        {hasTargetsData && (
          <TargetsStackedChart
            title="Other targets — destroyed + damaged"
            data={targetsStack}
            wfull
            sourcesByDate={sources}
          />
        )}
      </>}
    />
  );
}
