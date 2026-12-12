import mediazonaRoles from "@/data/mediazonaRoles.json";

// ─── Target classification IDs ────────────────────────────────────────────────
// Around 2026-03-20 SBS migrated drone-launch tracking from targetClassId 23
// ("Точки вильоту дронів") to targetClassId 37 ("ПУ БпЛА") on the live daily
// endpoint, but their previous-month rollup endpoint still folds the total
// back into 23 — so id 23 reads ~0 on daily charts but big monthly numbers on
// the monthly chart. Both ids are charted so the discrepancy is visible.
//
// Names below are SBS's own `targetClass` strings from the API payload (the
// ingest reads only targetClassId/hit/destroyed and drops the name), so they
// are the source's wording, not a reconstruction. The trailing block was added
// later — every id the API publishes, in ascending order, with the one that has
// never reported a single hit (34) last.
export const TARGET_IDS = [
  1, 2, 32, 9, 7, 18, 19, 3, 4, 5, 6, 21, 22, 24, 25, 30, 31, 37, 23, 33, 35, 26, 29, 10, 12, 41, 42, 43,
  8, 11, 13, 14, 16, 17, 20, 27, 28, 36, 38, 39, 40,
  // Commented out rather than deleted — both are real ids the API publishes,
  // they just have nothing to show. Re-enable here and in TARGET_LABELS (and
  // SBS_TARGETS in src/compare/registry.ts) if that changes.
  //   15 — "ОС РОВ", the personnel counter restated as a target class
  //   34 — "ППО", has never reported a hit in any month on record
  // 15, 34,
] as const;
export type TargetId = (typeof TARGET_IDS)[number];

export const TARGET_LABELS: Record<TargetId, string> = {
  1: "Tanks",
  2: "APCs / IFVs / ACVs",
  3: "Cannons, Howitzers",
  4: "Self Propelled Artillery",
  5: "MLRS (+ SAM / AA Guns until 2026-03)",
  6: 'Mortars',
  7: "Vehicles",
  9: 'Radars (Vehicles)',
  18: "Motorcycles",
  19: "Military buggies",
  21: "Shelters",
  22: "Dugouts",
  23: "Drone Launch Points (until 2026-03)",
  24: 'Copter UAVs',
  25: "Fixed-wing UAVs",
  26: "UGVs",
  29: 'Helicopters',
  30: 'Shaheds',
  31: "Gerberas",
  32: "SAM",
  33: 'AA guns',
  35: 'Anti-drone: UAV systems',
  37: "Drone Launch Points",
  10: "EW, trench",
  12: "EW, vehicle",
  41: "Fixed-wing planes",
  42: "Fleet",
  43: "Energy Nodes",

  // ── Published by the API all along, labelled here from 2026-09 ──────────────
  8:  "Radars / Comms (Trench)",      // РЛС та ЗС (окопні) — cf. 9, vehicle-mounted
  11: "EW, equipment",                // РЕБ (техніка) — cf. 10 trench, 12 auto
  13: "Antennas",                     // Антени
  14: "Network Equipment",            // Мережеве обладнання
  // 15 ("ОС РОВ", особовий склад російських окупаційних військ) is NOT a
  // separate target class: hit_15 equals personnel_killed + personnel_wounded
  // and destroyed_15 equals personnel_killed, exactly, in every month on
  // record. It is the personnel counter restated inside the target list, so
  // charting it would duplicate the personnel metrics already on the page.
  // 15: "Personnel (restates Killed + Wounded)",
  16: "Strategic Infrastructure",     // Стратегічна інфраструктура
  17: "Tactical Infrastructure",      // Тактична інфраструктура
  20: "Depots",                       // Склади
  27: "Cameras",                      // Камери
  28: "Other",                        // Інше
  36: "MLRS, portable",               // РСЗВ: Портативний — from 2026-07
  // "ОТ Склад …" — БК = боєкомплект, ПММ = паливно-мастильні матеріали,
  // майно = property/supplies. All three start 2026-07 and run alongside id 20
  // (Склади), which did not drop when they appeared. The "ОТ" prefix is not
  // expanded anywhere in the source.
  38: "Depot: Ammunition",            // ОТ Склад БК
  39: "Depot: Fuel",                  // ОТ Склад ПММ
  40: "Depot: Supplies",              // ОТ Склад майна
  // 34 ("ППО") has never reported a hit in any month on record — an empty
  // chart on every page it appears.
  // 34: "Air Defense (unspecified)",
};

// ─── Base numeric stat keys ───────────────────────────────────────────────────
export type BaseStatKey =
  | "personnel_killed"
  | "personnel_wounded"
  | "total_targets_hit"
  | "total_targets_destroyed"
  | "total_personnel_casualties"
  | "flights_strike"
  | "flights_recon";

export type HitKey = `hit_${TargetId}`;
export type DestroyedKey = `destroyed_${TargetId}`;
export type TargetStatKey = HitKey | DestroyedKey;
export type StatKey = BaseStatKey | TargetStatKey;

// ─── DB row shapes ────────────────────────────────────────────────────────────
export type DailyRow = {
  date: string;   // "YYYY-MM-DD"
  hour: number;
  is_today: boolean;
} & Record<StatKey, number | null>;

export type ProjectedKey = `${StatKey}_projected`;

export type MonthlyRow = {
  date: string;   // "YYYY-MM"
  is_current_month: boolean;
  projection_day: number | null;
  projection_days_in_month: number | null;
  projection_partial_day?: boolean;
} & Record<StatKey, number> & Partial<Record<ProjectedKey | `${StatKey}_daily_median`, number>>;

// ─── SBS sub-units ───────────────────────────────────────────────────────────
// The units publish the same counters the grouping total does, so their rows
// ARE `MonthlyRow` / `DailyRow` — no separate row shape, and every chart, label
// map and projection the SBS pages already use carries over untouched. What is
// new is only the unit itself.
//
// `slug` is the URL-facing id (`?site=sbs&page=monthly&unit=fenix`) and the key
// every stored row references. See scripts/sbs_units/README.md for why the
// ingest warns rather than quietly re-slugs when a unit is renamed.
export interface SbsUnit {
  slug: string;
  subdivision_id: string;
  division_id: string | null;
  title_uk: string | null;
  title_en: string | null;
  color: string | null;
  display_order: number | null;
  // Derived by the ingest from "still has a live daily period" — the API flags
  // nothing when a unit retires, it just stops issuing periods. Retired units
  // keep their history and stay selectable; the label carries the suffix.
  active: boolean;
  first_month: string | null;   // "YYYY-MM"
  last_month: string | null;    // "YYYY-MM"
}

// What the picker shows. The grouping total is not a row in the units table —
// it is `sbs.db` — so it is represented by this sentinel rather than being
// faked into the list.
export const SBS_UNIT_ALL = "all";

export function sbsUnitLabel(u: SbsUnit): string {
  const name = u.title_en || u.title_uk || u.slug;
  return u.active ? name : `${name} (retired)`;
}

// ─── Daily chart (one value per day) ─────────────────────────────────────────
export interface DailyDataPoint {
  date: string;
  value: number | null;
  is_today: boolean;
  // Optional caveat: when set, the chart highlights this point (warning-styled
  // dot) and shows the text under the tooltip's standard rows. Used today by
  // the RU MoD daily charts to surface the same "possible double-count" flag
  // that the monthly chart already shows on overlap-flagged months.
  note?: string;
}

// End-of-day projection for the current (still incomplete) day, derived from the
// historical intraday completion curve. Only meaningful for "today".
export interface EodEstimate {
  projected: number; // estimated settled end-of-day value
  fraction: number;  // 0..1 — share of the day's total already reported by `asOf`
  asOf: string;      // intraday checkpoint label, e.g. "14:00"
  bucket: string;    // the profile key it was read at — a clock hour, e.g. "14"
}

// ─── Hourly chart (one line per day, x-axis = hours) ─────────────────────────
export interface HourPoint {
  hour: number;
  value: number | null;
}

export interface DailyDaySeries {
  date: string;
  is_today: boolean;
  points: HourPoint[];
}

// ─── Monthly chart ────────────────────────────────────────────────────────────
export interface MonthlyDataPoint {
  date: string;
  value: number | null;
  gap?: number;
  projected?: number;
  projection_day?: number;
  projection_days_in_month?: number;
  projection_partial_day?: boolean;
  // The month's median day (utils/dailyMedian), for a source with daily figures.
  daily_median?: number;
  // The month's days with a figure, for a source summed from days — the
  // tooltip's "X of Y days" (utils/monthProjection monthCoverage).
  days_available?: number;
  note?: string; // optional caveat (e.g. possible double-count); shown in tooltip + flags the bar
}

// ─── Metric descriptor ────────────────────────────────────────────────────────
export type PairMode = "subset" | "sum";

export interface Metric {
  // Stable identity for React keys and any per-chart bookkeeping. NOT the same
  // thing as `key`: a key is the data column a chart reads, and two charts can
  // legitimately read the same one — the SBS daily view draws
  // total_personnel_casualties both on its own and paired against
  // personnel_killed. buildMetrics derives this; nothing else should invent one.
  id: string;
  key: StatKey;
  label: string;
  wfull?: boolean;
  pairedKey?: StatKey;
  pairedLabel?: string;
  primaryLabel?: string;
  pairMode?: PairMode;
  subsetLabel?: string;
}

// ─── App state ────────────────────────────────────────────────────────────────
export type Page = "daily" | "hourly" | "monthly" | "weekly";
// Every site, in picker order. `tier` groups the picker: the primary datasets
// are the ones the dashboard is built around, the secondary ones follow below.
//
// A site is named by two parts, and every name of it is built from them —
// the picker (siteMenuLabel), the page title (siteTitle) and the combined
// charts' metric labels (utils/combinedMetrics sourceLabel):
//   topic     what is reported, on which side: "RU Losses & UA Combat Stats".
//             Upper-cased in the picker.
//   reporter  who reports it, written exactly as shown everywhere: "RU MoD",
//             "ualosses.org" — never re-cased.
// The cadence is the page's, not the site's, so siteTitle takes it.
export type SiteTier = "primary" | "secondary";
export interface SiteInfo {
  key: string;
  topic: string;
  reporter: string;
  tier: SiteTier;
  // A site only some builds include (a dataset we back up but may not
  // redistribute): listed only where its build flag put it in SITE_REGISTRY.
  gated?: boolean;
}
export const SITES = [
  { key: "sbs", topic: "RU Losses & UA Combat Stats", reporter: "SBS", tier: "primary" },
  { key: "ru-attacks-gsua", topic: "RU Attacks & UA Combat Stats", reporter: "GSUA", tier: "primary" },
  { key: "ru-losses-gsua", topic: "RU Losses", reporter: "GSUA", tier: "primary" },
  { key: "ua-losses-ru-mod-john-felix", topic: "UA Losses", reporter: "RU MoD", tier: "primary", gated: true },
  { key: "ru-air-attacks-gsua", topic: "RU Missile & UAV Attacks", reporter: "GSUA / UA Air Command", tier: "primary" },
  { key: "ru-airdef-mod", topic: "UA UAV Attacks AD Reports", reporter: "RU MoD", tier: "primary" },
  { key: "sbu-alfa", topic: "RU Losses", reporter: "SBU Alfa", tier: "primary" },
  { key: "rubikon", topic: "UA Losses & RU Combat Stats", reporter: "Rubikon", tier: "primary" },
  { key: "mediazona", topic: "RU Personnel Losses", reporter: "Mediazona", tier: "primary" },
  { key: "cit-civilians", topic: "CIV Casualties", reporter: "CIT", tier: "primary" },
  { key: "ru-missiles-hur", topic: "RU Missile Stocks", reporter: "HUR", tier: "secondary" },
  { key: "ua-losses", topic: "UA Personnel Losses", reporter: "ualosses.org", tier: "secondary" },
  { key: "zelensky-weekly", topic: "RU Missile & UAV Attacks", reporter: "President UA", tier: "secondary" },
  { key: "body-exchanges", topic: "UA+RU Body Exchanges", reporter: "Koord. HQ / RBC", tier: "secondary" },
  { key: "pow-exchanges", topic: "UA+RU POW Exchanges", reporter: "Koord. HQ / RU MoD", tier: "secondary" },
] as const satisfies readonly SiteInfo[];
export type Site = (typeof SITES)[number]["key"];

export const siteInfo = (site: Site): SiteInfo => SITES.find((s) => s.key === site)!;

/** The page picker's name: "RU LOSSES & UA COMBAT STATS - SBS". */
export const siteMenuLabel = (s: SiteInfo) => `${s.topic.toUpperCase()} - ${s.reporter}`;

export type Cadence = "Hourly" | "Daily" | "Weekly" | "Monthly";

/** A page's title: "Daily RU Losses & UA Combat Stats - SBS", plus what the
 *  page is narrowed to (a sub-unit, directions) after " — ". A page without a
 *  cadence of its own (per exchange, per disclosure) passes none. */
export function siteTitle(site: Site, cadence?: Cadence, narrowedTo?: string): string {
  const s = siteInfo(site);
  return `${cadence ? `${cadence} ` : ""}${s.topic} - ${s.reporter}${narrowedTo ? ` — ${narrowedTo}` : ""}`;
}
export type LoadState = "idle" | "loading" | "ready" | "error";

// ─── Global stats (max + median + total across all data) ─────────────────────
export type Stat = { max: number; median: number; total: number };
export type GlobalStats = Record<StatKey, Stat>;

// ─── GSUA (General Staff UA) ──────────────────────────────────────────────────
// Schema mirrors scripts/gsua/schema.sql. `posts` carries the aggregate
// metrics (one row per snapshot); `directions` carries per-direction attacks
// keyed by (source, source_id).
export const GSUA_METRIC_KEYS = [
  "combat_engagements",
  "kabs_dropped",
  "air_strikes",
  "missile_strikes",
  "missiles_used",
  "kamikaze_drones",
  "shellings",
  "mlrs_shellings",
  "targets_destroyed",
] as const;
export type GsuaMetricKey = (typeof GSUA_METRIC_KEYS)[number];

export const GSUA_METRIC_LABELS: Record<GsuaMetricKey, string> = {
  combat_engagements: "Combat Engagements",
  kabs_dropped: "RU KABs Dropped",
  air_strikes: "RU Air Strikes",
  missile_strikes: "RU Missile Strikes",
  missiles_used: "RU Missiles Used",
  kamikaze_drones: "RU Kamikaze Drone Attacks",
  // The GS reports a bare "обстріл" count — every shelling of a position or
  // settlement, tube artillery + mortars + MLRS together. It says
  // "зі ствольної артилерії" when it means tube artillery specifically, which
  // this number is not, so don't label it "Artillery". `mlrs_shellings` is
  // the MLRS PART of this same total ("155 обстрілів, шість із яких – із
  // реактивних систем").
  shellings: "RU Shellings (all types)",
  mlrs_shellings: "RU MLRS Shellings",
  // UA forces' combined (aviation + missile troops + artillery) targets hit,
  // from the GS "Сили оборони уразили …" line. Targets destroyed, not sorties.
  targets_destroyed: "UA Targets Hit",
};

// Combat engagements split by whether the report named a direction for them
// (GsuaDirectionCoverageRow): `attributed` is the sum of the per-direction
// lines, `unattributed` the rest of the day's total. Combined-chart metrics,
// read from the coverage queries rather than the rows the others come from.
export const GSUA_COVERAGE_KEYS = [
  "combat_engagements_attributed",
  "combat_engagements_unattributed",
] as const;
export type GsuaCoverageKey = (typeof GSUA_COVERAGE_KEYS)[number];

export const GSUA_COVERAGE_LABELS: Record<GsuaCoverageKey, string> = {
  combat_engagements_attributed: "Combat Engagements — Attributed",
  combat_engagements_unattributed: "Combat Engagements — Unattributed",
};

export type GsuaDailyRow = {
  date: string;          // YYYY-MM-DD
  snapshot_at: string;   // ISO local Kyiv
  is_today: boolean;
  source: string;
} & Record<GsuaMetricKey, number | null>;

// Directions the General Staff folded into an existing line, mapped to the
// axis whose series the merged reports continue.
//
// From 2025-06-16 the GS reports "На Північно-Слобожанському і Курському
// напрямках" as one line with one figure. Because the figure is shared, the DB
// stores it on both rows with `attacks_group_size = 2`, and the fair-share
// divisor then charts half an assault each — 55% of those rows don't divide
// evenly, and a shared count of 1 (the single commonest value) becomes 0.5.
//
// The pair is the Kursk series continued rather than two series merging:
// Kursk was reported alone from 2024-09-23 to 2025-06-15, and
// N-Slobozhanshchyna has no independent history at all (1,295 paired reports,
// one lone appearance). So both rows fold back onto `Kursk` and the halves
// re-add to the integer the General Staff actually published.
//
// This is a judgement about what the sectors ARE, not something derivable from
// a report, which is why it lives here rather than in the ingest. Everything
// else maps to itself; the other always-paired lines (Volyn+Polissia,
// Chernihiv+Sumy) are "no offensive groupings" boilerplate that essentially
// never carries a count, so they never produce a fraction.
export const DIRECTION_AXIS: Record<string, string> = {
  "N-Slobozhanshchyna": "Kursk",
};

// Display name for an axis while it IS a joint line. The key stays `Kursk` so
// the series stays continuous across the merge, but the label is chosen per
// window from the data (see `mergedAxes`): a window entirely before the merge
// reads "Kursk", one entirely after reads the joint name, and one that spans
// the changeover says so with the month it happened. Nothing here hardcodes
// that date — it is read off the reports.
export const DIRECTION_AXIS_JOINT_LABEL: Record<string, string> = {
  Kursk: "Kursk / Pn. Slobozhanshchyna",
};

export function directionAxis(direction: string): string {
  return DIRECTION_AXIS[direction] ?? direction;
}

// Per-date breakdown of the day's `combat_engagements` count by direction.
// `attributed` is the sum of `byDirection`; `unattributed` = max(0, total -
// attributed). All fields come from the SAME canonical post per date so the
// delta is an honest per-report gap, not a cross-report subtraction.
export interface GsuaDirectionCoverageRow {
  date: string;
  total: number | null;                    // combat_engagements from canonical post
  attributed: number;                      // SUM(byDirection)
  unattributed: number;                    // total - attributed, clamped to 0
  byDirection: Record<string, number>;     // AXIS → attacks (>0 only), see DIRECTION_AXIS
  // Axes whose figure on THIS date came from a jointly-reported line — i.e. a
  // direction was folded into them by DIRECTION_AXIS. Lets a chart name the
  // axis for the window it is actually showing instead of assuming the
  // composition it has today.
  mergedAxes?: string[];
  // `snapshot_at` of the report this bucket was built from, daily only. When
  // its date equals the bucket's, the day's wrap-up report (posted the next
  // morning) isn't in yet, so the figures are an interim reading.
  snapshot_at?: string | null;
  is_today: boolean;
  // Monthly only, on the month in progress: its end-of-month projection, each
  // stack extrapolated from the month's complete days (projectCoverageMonth).
  projection?: GsuaCoverageProjection;
}

export interface GsuaCoverageProjection {
  completedDays: number;
  daysInMonth: number;
  partialDay: boolean;
  total: number | null;
  unattributed: number | null;
  byDirection: Record<string, number>;
}

export type GsuaGlobalStats = Record<GsuaMetricKey, Stat>;
export type GsuaCoverageGlobalStats = Record<GsuaCoverageKey, Stat>;

export type GsuaMonthlyRow = {
  date: string; // "YYYY-MM"
  is_current_month: boolean;
  projection_day: number | null;
  projection_days_in_month: number | null;
  projection_partial_day?: boolean;
} & Record<GsuaMetricKey, number | null> & Partial<Record<`${GsuaMetricKey}_projected` | `${GsuaMetricKey}_daily_median` | `${GsuaMetricKey}_days`, number>>;

// ─── RU Losses (PetroIvaniuk dataset → ru-losses-gsua-petroivaniuk.db) ─────────
// Daily Russian losses (personnel + equipment) as reported by the Ukrainian
// General Staff, via PetroIvaniuk's machine-readable mirror. The ingest diffs
// the source's cumulative totals into per-day increments, so each `daily_losses`
// row is one day. Keys/order mirror scripts/ru_losses/ingest.py.
export const RU_LOSSES_METRIC_KEYS = [
  "personnel",
  "tanks",
  "apv",
  "artillery",
  "mlrs",
  "aaws",
  "aircraft",
  "helicopters",
  "uav",
  "vehicles",
  "boats",
  "se",
  "missiles",
  "ugs",
  "captive",
] as const;
// The losses pages' synthetic "all targets" total: every category but POWs.
export const RU_LOSSES_TARGET_KEYS = RU_LOSSES_METRIC_KEYS.filter((k) => k !== "captive");
export type RuLossesMetricKey = (typeof RU_LOSSES_METRIC_KEYS)[number];

export const RU_LOSSES_METRIC_LABELS: Record<RuLossesMetricKey, string> = {
  personnel: "Personnel",
  tanks: "Tanks",
  apv: "Armoured Vehicles",
  artillery: "Artillery Systems",
  mlrs: "MLRS",
  aaws: "Anti-Aircraft Systems",
  aircraft: "Aircraft",
  helicopters: "Helicopters",
  uav: "UAV",
  vehicles: "Vehicles & Fuel Tanks",
  boats: "Boats",
  se: "Special Equipment",
  missiles: "Cruise Missiles",
  ugs: "Unmanned Ground Systems",
  captive: "POW (Captured)",
};

export type RuLossesDailyRow = {
  date: string;        // YYYY-MM-DD
  is_today: boolean;
} & Record<RuLossesMetricKey, number | null>;

export type RuLossesGlobalStats = Record<RuLossesMetricKey, Stat>;

export type RuLossesMonthlyRow = {
  date: string; // "YYYY-MM"
  is_current_month: boolean;
  projection_day: number | null;
  projection_days_in_month: number | null;
  projection_partial_day?: boolean;
} & Record<RuLossesMetricKey, number | null>
  & Partial<Record<`${RuLossesMetricKey}_projected` | `${RuLossesMetricKey | "targets"}_daily_median` | `${RuLossesMetricKey | "targets"}_days`, number>>;

// ─── UA Losses claimed by the RU MoD (John Felix's sheet → ua-losses-ru-mod-john-felix.db) ─
// The categories are the MoD's own "since the start" tally — plus radars, EW
// stations and the munitions it claims to have shot down, which it never
// totals and are summed from the itemisation — read off the `daily` view
// (scripts/ua_losses_ru_mod), which diffs those running totals into one row
// per loss day (report day − 1, like the GSUA series). The MoD does not split tanks from other
// armoured vehicles; Felix's itemisation of the report text does, but only
// completely from 2025, so the split is a breakdown of `armour`, not a chart.
export const UA_LOSSES_RU_MOD_METRIC_KEYS = [
  "personnel",
  "armour",
  "artillery",
  "mlrs",
  "air_defense",
  "aircraft",
  "helicopters",
  "uav",
  "vehicles",
  "radars",
  "ew",
  "captured",
  "intercepted_cruise",
  "intercepted_ballistic",
  "intercepted_mlrs_rockets",
  "intercepted_guided_bombs",
] as const;
// As RU_LOSSES_TARGET_KEYS: every category but POWs.
export const UA_LOSSES_RU_MOD_TARGET_KEYS = UA_LOSSES_RU_MOD_METRIC_KEYS.filter((k) => k !== "captured");
export type UaLossesRuModMetricKey = (typeof UA_LOSSES_RU_MOD_METRIC_KEYS)[number];

export const UA_LOSSES_RU_MOD_METRIC_LABELS: Record<UaLossesRuModMetricKey, string> = {
  personnel: "Personnel",
  armour: "Tanks & Armoured Vehicles",
  artillery: "Artillery & Mortars",
  mlrs: "MLRS",
  air_defense: "Anti-Aircraft Systems",
  aircraft: "Aircraft",
  helicopters: "Helicopters",
  uav: "UAV",
  vehicles: "Military Motor Vehicles",
  radars: "Radars",
  ew: "EW Stations",
  captured: "POW (Captured)",
  intercepted_cruise: "Cruise Missiles Shot Down",
  intercepted_ballistic: "Ballistic Missiles Shot Down",
  intercepted_mlrs_rockets: "MLRS Rockets Shot Down",
  intercepted_guided_bombs: "Guided Bombs Shot Down",
};

// The itemised armour subgroups, in the order the sheet lists them.
export const UA_LOSSES_RU_MOD_ARMOUR_KEYS = [
  "armour_tanks", "armour_ifv", "armour_apc", "armour_acv", "armour_other",
] as const;
export type UaLossesRuModArmourKey = (typeof UA_LOSSES_RU_MOD_ARMOUR_KEYS)[number];

export const UA_LOSSES_RU_MOD_ARMOUR_LABELS: Record<UaLossesRuModArmourKey, string> = {
  armour_tanks: "Tanks",
  armour_ifv: "IFVs",
  armour_apc: "APCs",
  armour_acv: "ACVs (MRAPs, armoured cars)",
  armour_other: "Other",
};

export type UaLossesRuModDailyRow = {
  date: string;        // YYYY-MM-DD, the loss day (report day − 1)
  is_today: boolean;
  // Tooltip notes from the ingest's `annotations`, by section ('*' = every
  // metric): a correction to the sheet, or a day that reads wrong otherwise.
  notes?: Partial<Record<string, string>>;
} & Record<UaLossesRuModMetricKey | UaLossesRuModArmourKey, number | null>;

export type UaLossesRuModGlobalStats = Record<UaLossesRuModMetricKey, Stat>;

export type UaLossesRuModMonthlyRow = {
  date: string; // "YYYY-MM"
  is_current_month: boolean;
  projection_day: number | null;
  projection_days_in_month: number | null;
  projection_partial_day?: boolean;
} & Record<UaLossesRuModMetricKey, number | null> & Record<UaLossesRuModArmourKey, number>
  & Partial<Record<`${UaLossesRuModMetricKey}_projected` | `${UaLossesRuModMetricKey | "targets"}_daily_median` | `${UaLossesRuModMetricKey | "targets"}_days`, number>>;

// ─── UA Losses (ualosses.org daily personnel losses → ua-losses.db) ───────────
// Confirmed, named Ukrainian military losses aggregated per day, broken out by
// status. The raw daily total (`number`) is stored in the DB but deliberately
// NOT charted — it lumps together fundamentally different outcomes (killed,
// missing, captured, released), which is misleading as a single "losses" line.
// Chart the status split instead. (`number` = dead + missing + prisoner +
// released, so the total is still recoverable by stacking these.)
export const UA_LOSSES_METRIC_KEYS = [
  "dead",
  "missing",
  "prisoner",
  "released",
] as const;
export type UaLossesMetricKey = (typeof UA_LOSSES_METRIC_KEYS)[number];

export const UA_LOSSES_METRIC_LABELS: Record<UaLossesMetricKey, string> = {
  dead: "Deaths",
  missing: "Missing",
  prisoner: "POW (Captured)",
  released: "POW (Released)",
};

export type UaLossesDailyRow = {
  date: string;        // YYYY-MM-DD
  is_today: boolean;
} & Record<UaLossesMetricKey, number | null>;

export type UaLossesGlobalStats = Record<UaLossesMetricKey, Stat>;

export type UaLossesMonthlyRow = {
  date: string; // "YYYY-MM"
  is_current_month: boolean;
  projection_day: number | null;
  projection_days_in_month: number | null;
  projection_partial_day?: boolean;
} & Record<UaLossesMetricKey, number | null> & Partial<Record<`${UaLossesMetricKey}_projected` | `${UaLossesMetricKey}_daily_median` | `${UaLossesMetricKey}_days`, number>>;

// ─── RU Air Attacks (piterfm Kaggle → ru-air-attacks-gsua.db) ─────────────────
// Russian missile/UAV strikes on Ukraine, digitized by piterfm from the UA Air
// Force + General Staff reports. Each source row is launched/destroyed per weapon
// model; scripts/missile_attacks/ingest.py derives a `category`
// (drone/cruise/ballistic/other) and the frontend reads the `daily_by_category`
// view. "all" = sum across every category (including the small "other" bucket).
// "intercepted" is the source's `destroyed` count.
export const ATTACK_CATEGORY_KEYS = ["all", "drone", "cruise", "ballistic"] as const;
export type AttackCategoryKey = (typeof ATTACK_CATEGORY_KEYS)[number];
// The three real DB categories charted as launched-vs-intercepted (no "all", no
// "other"); "all" is computed, "other" is folded into "all" only.
export const ATTACK_DB_CATEGORIES = ["drone", "cruise", "ballistic"] as const;
export type AttackDbCategory = (typeof ATTACK_DB_CATEGORIES)[number];

export const ATTACK_CATEGORY_LABELS: Record<AttackCategoryKey, string> = {
  all: "All — Drones + Missiles",
  drone: "Drones",
  cruise: "Cruise Missiles",
  ballistic: "Ballistic Missiles",
};

export type AttackMetricCol = `${AttackCategoryKey}_launched` | `${AttackCategoryKey}_intercepted`;

// What the Air Force says the night's strikes did: "hits at N locations, debris
// fell at M" (piterfm's `num_hit_location` / `num_fall_fragment_location`,
// reported since 2025-05-24). One figure per REPORT, not per weapon — it sits
// on the report's main row, sometimes repeated on another of its rows — so the
// hook counts it once per report and sums a day's reports. A day without one
// is null (not reported), never 0.
export const AIR_IMPACT_KEYS = ["impact_hit", "impact_debris"] as const;
export type AirImpactKey = (typeof AIR_IMPACT_KEYS)[number];
export const AIR_IMPACT_LABELS: Record<AirImpactKey, string> = {
  impact_hit: "Locations Hit",
  impact_debris: "Locations Hit by Falling Debris",
};

// Ukraine's Air Force stopped publishing exact ballistic-missile launched /
// intercepted figures on 2026-08-13, citing operational security. piterfm marks
// those rows `status_data='hidden'` and carries a placeholder 0, so anything
// that SUMs the raw column reads a withheld attack as "nothing was launched".
// The hook maps them to null; UNDISCLOSED_NOTE is the caveat the charts show in
// their place. Often the report still gives the intercepts and withholds only
// the launches — those count, and UNDISCLOSED_PARTIAL_NOTE is the caveat for a
// figure that includes them or leaves a fully withheld attack out.
export const UNDISCLOSED_NOTE =
  "Ukrainian Air Force stopped publishing ballistic missile counts on 11.08.2026.";
export const UNDISCLOSED_PARTIAL_NOTE =
  "Includes attacks reported without full figures only as far as given — usually just the intercepts (UA stopped publishing ballistic missile counts on 11.08.2026). Launched is a lower bound, so the interception rate is an upper bound.";

// Featured weapon models charted individually on the air-attacks pages.
// Listed in the same `model` string the DB stores; the page renders a chart per
// entry alongside the per-category charts. Extend as needed — purely additive,
// no other code references the slugs directly.
// Iskander-M is the only standalone model that's both currently active and
// reported as its own row in piterfm's data (Shahed-136/131 ≈ the "drone"
// category, and X-101/Kalibr increasingly land inside "X and Y" bundle rows
// from late 2025 onward — see makeModelPairDataset comment).
export const FEATURED_MODELS = ["Iskander-M"] as const;
export type FeaturedModel = (typeof FEATURED_MODELS)[number];

export type RuAirAttacksModelDailyRow = {
  date: string; // YYYY-MM-DD
  is_today: boolean;
  // null when this model's only rows for the date were withheld upstream
  // (see UNDISCLOSED_NOTE) — charted as a gap, not as 0.
  launched: number | null;
  intercepted: number | null;
};

// One model's contribution to a single (date, category) cell, used to render
// the per-model breakdown tooltip on the daily category charts.
export type ModelBreakdownEntry = {
  model: string;
  launched: number;
  // null when the count exists but upstream didn't itemize it — a sub-type
  // entry naming how many were launched without saying how many were shot
  // down (see ATTACK_SUBTYPE_LABELS). Rendered "—", not 0. Absent for a
  // breakdown with no second count at all (the RU MoD claims' armour split),
  // which then renders no subset cell.
  intercepted?: number | null;
  // True when every row behind this entry was flagged `status_data='hidden'`
  // upstream — the attack was reported but its counts were withheld, so
  // `launched`/`intercepted` are placeholders. Rendered as "not disclosed"
  // rather than as the 0 the CSV carries. See UNDISCLOSED_NOTE.
  undisclosed?: boolean;
  // True when some row behind this entry was withheld but still gave a figure
  // — typically the intercepts, with launched copied from them. `launched` is
  // then a lower bound: rendered "≥ N", with no rate. See UNDISCLOSED_PARTIAL_NOTE.
  lowerBound?: boolean;
  // True for a sub-type itemized *inside* the entry above it, whose counts are
  // a subset of that entry rather than another sibling adding to the total.
  // Rendered indented and without a share cell. See ATTACK_SUBTYPE_LABELS.
  nested?: boolean;
};

// Weapon sub-types piterfm itemizes inside a parent weapon row, via the
// `destroyed_types` column (added Aug 2026; first populated row reached our DB
// on 2026-08-23). The Air Force reports an overnight raid as a single
// "Shahed-136/131" line and then names the few Banderol cruise missiles or
// jet-powered airframes among them, so these counts are *part of* that row —
// hence "of which", which is what stops them reading as siblings that add to
// the category total. A sub-type absent from a day means it wasn't itemized,
// not that none flew, which is why this is a tooltip detail rather than a
// series of its own.
export const ATTACK_SUBTYPE_LABELS: Record<string, string> = {
  Banderol: "of which Banderol",
  Turbojet: "of which jet-powered",
};

// Which category an itemized sub-type really belongs to. A sub-type that
// matches its parent's category stays inside it as an "of which" row; one that
// doesn't is carved out of the parent and counted under its own weapon, because
// the parent row's category is wrong for it.
//
// `Banderol` is the S8000 — a jet-powered cruise missile, not an airframe — and
// the ingest already classifies the standalone `model='Banderol'` rows as
// `cruise` (scripts/missile_attacks/ingest.py, CRUISE_MODELS). The Air Force
// counts it inside the night's UAV headline, so an itemization inherits `drone`
// from the row it was reported in; moving it applies the classification we had
// already made everywhere else. `Turbojet` is a jet-powered Geran airframe and
// stays a drone.
export const ATTACK_SUBTYPE_CATEGORY: Record<string, AttackDbCategory> = {
  Banderol: "cruise",
  // The same missile, as piterfm names it once the Dan-T variant is in the mix.
  "Banderol/Dan-T": "cruise",
  Turbojet: "drone",
};

export function attackSubtypeLabel(subtype: string): string {
  return ATTACK_SUBTYPE_LABELS[subtype] ?? `of which ${subtype}`;
}

export type RuAirAttacksModelMonthlyRow = {
  date: string; // YYYY-MM
  is_current_month: boolean;
  projection_day: number | null;
  projection_days_in_month: number | null;
  projection_partial_day?: boolean;
  launched: number;
  intercepted: number;
  launched_projected?: number;
  intercepted_projected?: number;
  launched_daily_median?: number;
  intercepted_daily_median?: number;
};

export type RuAirAttacksDailyRow = {
  date: string;        // YYYY-MM-DD (date of attack window start)
  is_today: boolean;
  // Categories whose counts UA withheld on this date (see UNDISCLOSED_NOTE).
  // Their `${cat}_launched` / `${cat}_intercepted` cells are null when nothing
  // was disclosed at all, so the chart draws a gap instead of dropping to 0.
  // `all_*` stays a number — the sum of what *was* disclosed, i.e. a lower
  // bound — and this list is what tells the tooltip to say so.
  undisclosed?: AttackDbCategory[];
} & Record<AttackMetricCol, number | null>
  & Record<AirImpactKey, number | null>;

export type RuAirAttacksGlobalStats = Record<
  AttackCategoryKey,
  { launched: Stat; intercepted: Stat }
> & { impacts?: Record<AirImpactKey, Stat> };

// Monthly = launched + intercepted sums per category. Bare category key holds
// the launched sum (legacy); `${c}_intercepted` holds the destroyed sum.
export type RuAirAttacksMonthlyRow = {
  date: string; // "YYYY-MM"
  is_current_month: boolean;
  projection_day: number | null;
  projection_days_in_month: number | null;
  projection_partial_day?: boolean;
  // Categories with at least one withheld day this month. Unlike the daily
  // row these stay numbers: a month with some days disclosed still has a real
  // partial sum, which this flags as a lower bound rather than blanking.
  undisclosed?: AttackDbCategory[];
} & Record<AttackCategoryKey, number>
  & Record<`${AttackCategoryKey}_intercepted`, number>
  & Partial<Record<`${AttackCategoryKey}${"" | "_intercepted"}_${"projected" | "daily_median"}`, number>>
  // The month's sum of the daily figures; null for a month with none (before
  // the series began). `_days` is how many of its days had one — the
  // "Sum of X of Y days" note.
  & Record<AirImpactKey, number | null>
  & Partial<Record<`${AirImpactKey}_${"days" | "projected" | "daily_median"}`, number>>;

// ─── RU Air Defense (MoD Telegram → ru-mod-ad.db) ─────────────────────────────
// Russian MoD claims of Ukrainian UAVs intercepted/downed over Russia, parsed
// from @mod_russia (scripts/ru_mod/ingest.py). Each `ad_reports` row is one ПВО
// post; we aggregate per "drone-day" (MSK date of the report window's end), and
// split by reporting window: overnight vs daytime. Unverified claims; "downed"
// is a floor for "launched". Stats mirror the {max, median} shape used elsewhere.
export type RuAdStat = Stat;

export type RuAdDailyRow = {
  date: string;        // YYYY-MM-DD (MSK drone-day)
  is_today: boolean;
  total: number | null;
  night: number | null;
  day: number | null;
  reports: number;
  // Counts of posts on this day flagged with an overlap caveat (possible
  // double-count), split by which series they roll up into so the daily
  // chart can mark night/day independently. `overlap_total` = total flagged
  // reports (== night + day).
  overlap_total: number;
  overlap_night: number;
  overlap_day: number;
  // Part of `total` that came from a report the MoD phrased as «воздушных целей»
  // (air targets — a superset of UAVs that can include missiles), so it isn't a
  // pure drone count. 0 on a normal day; see ad_reports.unit / scripts/ru_mod.
  air_target_drones: number;
  // Newline-joined "HH:MM→HH:MM: <caveat>" lines for each flagged report —
  // overlap notes and air-target wording alike. Null when nothing on this
  // day/series is flagged. The chart renders each line verbatim so the reader
  // knows exactly which window(s) carry the caveat.
  caveat_note_total: string | null;
  caveat_note_night: string | null;
  caveat_note_day: string | null;
};

export type RuAdGlobalStats = { total: RuAdStat; night: RuAdStat; day: RuAdStat };

// The RU MoD daily page's two charts, named here because the monthly page's
// charts drill down to them by these titles' anchors.
export const RU_MOD_DAILY_TOTAL_TITLE = "UAVs Downed — Daily Total";
export const RU_MOD_DAILY_WINDOWS_TITLE = "By Reporting Window — Overnight vs Daytime";

export type RuAdMonthlyRow = {
  date: string; // "YYYY-MM"
  is_current_month: boolean;
  projection_day: number | null;
  projection_days_in_month: number | null;
  projection_partial_day?: boolean;
  total: number | null;
  night: number | null;
  day: number | null;
  // count of reports in the month flagged with an overlap caveat (possible
  // double-count) — see ad_reports.notes / scripts/ru_mod.
  overlap_reports: number;
  // count of reports in the month phrased as «воздушных целей» (air targets,
  // not a pure drone count) and the drones they contributed — see ad_reports.unit.
  air_target_reports: number;
  air_target_drones: number;
} & Partial<Record<`${"total" | "night" | "day"}_${"projected" | "daily_median" | "days"}`, number>>;

// ─── SBU Alfa (ssu.gov.ua monthly recap → sbu-alfa.db) ─────────────────────────
// SBU's "TOP-1 серед підрозділів Сил оборони" monthly recap (running since
// 2026-03). Numbers are unit self-reports — destroyed/damaged enemy assets — so
// frame them in the UI as claims, not verified counts. Casualties are the qualified one —
// "понад N" (at_least), "майже N" / "майже 11 тис." (approx); other counters are
// bare numbers (exact). See
// scripts/sbu_alfa/parse.py for the bound model (mirrors HUR's reports.json).
export const SBU_ALFA_CATEGORY_KEYS = [
  // SBU's «знешкодили» — killed and wounded together;
  // split into the two below from 2026-11.
  "enemy_casualties",
  "enemy_killed",
  "enemy_wounded",
  // Synthesised by useDatabaseSbuAlfa, not stated by SBU: the sum of every
  // category it listed, personnel included (matching how Rubikon counts
  // «Живая сила»). NOT comparable with `targets_total` — that's SBU's "N інших
  // цілей" ("N OTHER targets"), which excludes the casualties line. A lower bound
  // twice over: casualties are "понад N" ("over"), and the equipment list is
  // introduced with "серед" ("among") the objects hit.
  "targets_enumerated",
  "targets_total",
  "targets_destroyed",
  "targets_damaged",
  "drones",
  "drone_crews",
  "comms",
  "fortifications",
  "vehicles_auto_total",
  "artillery",
  "armored_total",
  "tanks",
  "ifvs",
  "air_defense",
  "radar",
  "command_posts",
  "mlrs",
  "missile_systems",
  "aircraft",
  "watercraft",
  "depots",
  "infrastructure",
  "vehicles_light",
  "vehicles_moto",
  "vehicles_trucks",
] as const;
export type SbuAlfaCategoryKey = (typeof SBU_ALFA_CATEGORY_KEYS)[number];

export const SBU_ALFA_CATEGORY_LABELS: Record<SbuAlfaCategoryKey, string> = {
  enemy_casualties: "Personnel Casualties",
  enemy_killed: "Personnel Killed",
  enemy_wounded: "Personnel Wounded",
  targets_enumerated: "All targets engaged — sum of categories",
  targets_total: "Other targets — total",
  targets_destroyed: "Other targets — destroyed",
  targets_damaged: "Other targets — damaged",
  drones: "Drones (UAVs)",
  drone_crews: "UAV crews",
  comms: "Comms / surveillance",
  fortifications: "Fortifications / engineering",
  vehicles_auto_total: "Vehicles (combined)",
  vehicles_light: "Vehicles — light",
  vehicles_moto: "Vehicles — motorcycles",
  vehicles_trucks: "Vehicles — trucks",
  artillery: "Artillery / SPGs",
  armored_total: "Armored vehicles (total)",
  tanks: "Tanks",
  ifvs: "IFVs / combat armored",
  air_defense: "Air defense systems",
  radar: "Radars",
  command_posts: "Command posts",
  mlrs: "MLRS",
  missile_systems: "Tactical missile systems (OTRK)",
  aircraft: "Aircraft",
  watercraft: "Watercraft",
  depots: "Ammo / supply depots",
  infrastructure: "Infrastructure objects",
};

export type SbuAlfaBound = "exact" | "at_least" | "approx" | "up_to" | "range";

// One row per (period, category) — what the chart consumes. `period` is YYYY-MM
// for monthly recaps. `bound` lets the UI prefix "≥" for at_least, "~" for
// approx, etc., and `raw_label` carries the verbatim Ukrainian phrasing for the
// tooltip (audit / credibility).
//
// `derived` is true for rows the hook computes from other rows (e.g. summing
// vehicles_light + vehicles_moto + vehicles_trucks into vehicles_auto_total
// for months SBU's press release split into three buckets). The page uses
// this to flag the value in the tooltip — it's our arithmetic, not SBU's.
export interface SbuAlfaCounterRow {
  period: string;
  category: SbuAlfaCategoryKey;
  value: number;
  value_max: number | null;
  bound: SbuAlfaBound;
  raw_label: string | null;
  url: string;
  published_at: string | null;
  derived: boolean;
  derivation_note?: string;
}

// ─── President's weekly strike tally (zelensky-weekly.db) ─────────────────────
// One row of the DB's `weekly` view (scripts/zelensky_weekly/schema.sql): the
// tally chosen for an ISO week. A weapon the post didn't name is null. Every
// figure is rounded by the source; `*_bound` is its hedge.
export const ZELENSKY_CATEGORIES = ["drones", "bombs", "missiles"] as const;
export type ZelenskyCategory = (typeof ZELENSKY_CATEGORIES)[number];
export type ZelenskyBound = "exact" | "at_least" | "at_most" | "approx";

export const ZELENSKY_CATEGORY_LABELS: Record<ZelenskyCategory, string> = {
  drones: "RU Strike Drones Launched",
  bombs: "RU Guided Aerial Bombs (KAB)",
  missiles: "RU Missiles Launched",
};

export interface ZelenskyWeekRow {
  period: string;        // ISO week, 'YYYY-Www'
  period_start: string;  // Monday
  period_end: string;    // Sunday
  post_id: number;
  posted_at: string;     // UTC ISO8601
  url: string;
  drones: number | null;
  drones_bound: ZelenskyBound | null;
  bombs: number | null;
  bombs_bound: ZelenskyBound | null;
  missiles: number | null;
  missiles_bound: ZelenskyBound | null;
  // Of the drones, the jet-powered ones — a count or a percentage, whichever
  // the post gave (since late summer 2026, and not every week). Detail shown
  // in the drones tooltip, not a series of its own.
  jet_drones: number | null;
  jet_drones_bound: ZelenskyBound | null;
  jet_drones_pct: number | null;
  jet_drones_pct_bound: ZelenskyBound | null;
}

// ─── Rubikon (Telegram monthly recap → rubikon.db) ────────────────────────────
// Центр «Рубикон» is a Russian UAV unit; its Telegram channel posts one recap
// of the previous month on the 3rd–4th (running since 2026-01). Numbers are
// unit self-reports — frame them in the UI as claims, not verified counts.
//
// The unit says «Поражены» — *engaged* — with NO destroyed/damaged split, so
// unlike SBS there is one number per category. Two of the post's numbers are
// NOT targets engaged, which is what RubikonKind encodes:
//   sorties        — "боевых вылетов": unit activity, not damage.
//   engaged        — the "Поражены:" list.
//   ew_suppressed  — drones JAMMED by electronic warfare, not struck. Charted
//                    in its own section with a caveat note on every bar so it
//                    can never be read as part of the engaged total.
// See scripts/rubikon/parse.py — the keys below mirror its CATEGORY_ORDER.
export const RUBIKON_CATEGORY_KEYS = [
  "combat_sorties",
  // Synthesised by useDatabaseRubikon, not stated by Rubikon: the sum of every
  // «Поражены» category. Clean to total because the unit's categories are
  // disjoint lines with no parent/child nesting. Deliberately excludes combat
  // sorties (activity, not damage) and EW-suppressed drones (jammed, not
  // struck) — the two counters that aren't targets engaged.
  "targets_engaged_all",
  "personnel",
  "tanks",
  "afv_ifv",
  "apc",
  "spg",
  "towed_artillery",
  "mlrs",
  "radar_ew",
  "comms",
  "uav_control_points",
  "engineering_vehicles",
  "motorcycles",
  "vehicles",
  "uav",
  "ugv",
  "baba_yaga",
  "fire_weapons",
  "mortars",
  "deployment_points",
  "engineering_structures",
  "fortifications",
  "depots",
  "life_support",
  "decoys",
  "sam",
  "aa_guns",
  "command_posts",
  "atgm",
  "fixed_wing_uav",
  "uav_ew_suppressed",
] as const;
export type RubikonCategoryKey = (typeof RUBIKON_CATEGORY_KEYS)[number];

// English labels follow Rubikon's own terminology, EXCEPT where a category is
// semantically identical to one this app already charts — then it reuses that
// existing wording so the same thing reads the same everywhere:
//   towed_artillery    ← TARGET_LABELS[3]  "Cannons, Howitzers"
//   spg                ← TARGET_LABELS[4]  "Self Propelled Artillery"
//   uav_control_points ← TARGET_LABELS[37] "Drone Launch Points" (same term,
//                        "ПУ БпЛА" / "Пункты управления БПЛА")
//   sam / aa_guns      ← TARGET_LABELS[32] / [33]
//   motorcycles / vehicles / mortars ← TARGET_LABELS[18] / [7] / [6]
//   fixed_wing_uav     ← TARGET_LABELS[25], ugv ← TARGET_LABELS[26]
//   personnel          ← RU_LOSSES_METRIC_LABELS.personnel
export const RUBIKON_CATEGORY_LABELS: Record<RubikonCategoryKey, string> = {
  combat_sorties: "Combat Sorties",
  targets_engaged_all: "All targets engaged — sum of categories",
  personnel: "Personnel",
  tanks: "Tanks",
  // Rubikon counts "ББМ, БМП" and "Бронетранспортеры" as two separate lines,
  // so we can't collapse them into SBS's combined "APCs / IFVs / ACVs".
  afv_ifv: "IFVs / Armoured Combat Vehicles",
  apc: "APCs",
  spg: "Self Propelled Artillery",
  towed_artillery: "Cannons, Howitzers",
  mlrs: "MLRS",
  mortars: "Mortars",
  atgm: "ATGMs",
  // «Огневые средства» — "fire assets", anything that delivers fire. The same
  // list counts mortars, towed guns, SPGs, MLRS, ATGMs, SAMs and AA guns on
  // their own lines, so this is the residual: crew-served infantry weapons
  // and unclassified firing points. Our reading of the term, not a translation
  // — see scripts/rubikon/README.md.
  fire_weapons: "Crew-Served Weapons",
  sam: "SAM",
  aa_guns: "AA guns",
  // "РЛС, РЭР, РЭБ" is ONE line in the source — radar, SIGINT and EW counted
  // together. Not split here because the source doesn't split it.
  radar_ew: "Radar / SIGINT / EW",
  comms: "Communication Systems",
  uav_control_points: "Drone Launch Points",
  command_posts: "Command Posts",
  // "ПВД / ОП" — пункт временной дислокации / опорный пункт.
  deployment_points: "Deployment Points / Strongpoints",
  engineering_structures: "Engineering Structures",
  fortifications: "Fortifications",
  depots: "Ammo / Fuel Depots",
  life_support: "Life-Support Equipment",
  engineering_vehicles: "Engineering Vehicles",
  motorcycles: "Motorcycles",
  vehicles: "Vehicles",
  decoys: "Decoys / Mockups",
  uav: "UAVs",
  // Russian nickname for Ukraine's heavy multirotor night-bomber drones.
  baba_yaga: "«Baba Yaga» Heavy UAVs",
  fixed_wing_uav: "Fixed-wing UAVs",
  ugv: "UGVs",
  uav_ew_suppressed: "UAVs Suppressed by EW",
};

export type RubikonKind = "sorties" | "engaged" | "ew_suppressed";

// The two categories that are NOT part of the "Поражены" (engaged) list. The
// page charts them outside the targets grid; `combat_sorties` is activity and
// `uav_ew_suppressed` is jamming, and neither belongs in a targets total.
export const RUBIKON_SORTIES_KEY = "combat_sorties" satisfies RubikonCategoryKey;
export const RUBIKON_EW_KEY = "uav_ew_suppressed" satisfies RubikonCategoryKey;
// Synthetic roll-up of the «Поражены» list; charted on its own, never inside
// the per-category grid (it would be its own parent there).
export const RUBIKON_TARGETS_TOTAL_KEY = "targets_engaged_all" satisfies RubikonCategoryKey;

// One row per (period, category) — what the charts consume. `period` is YYYY-MM.
// `raw_label` is the verbatim Russian phrasing, shown in tooltips for audit.
export interface RubikonCounterRow {
  period: string;
  category: RubikonCategoryKey;
  kind: RubikonKind;
  value: number;
  raw_label: string | null;
  url: string;
  posted_at: string;
  // True for rows the hook computes rather than the parser storing — today
  // just `targets_engaged_all`. The page turns this into a tooltip note so a
  // reader can tell our arithmetic from Rubikon's own figures.
  derived?: boolean;
  derivation_note?: string;
}

// ─── Rubikon published strike episodes («Итоги <месяца>» → rubikon.db) ────────
// INGESTED BUT NOT SURFACED. The types below describe rows that
// scripts/rubikon/parse_digest.py stores under report_type='monthly_digest';
// no page reads them today. Kept so the shape is documented next to the data
// and re-adding a view is a small change, not a re-derivation.
//
// Why there's no page: these are counts of the strike videos the channel
// PUBLISHED, tallied by category — the same tally Lostarmour maintains from
// those videos (every post footer links «Статистика «Рубикона» на Lostarmour»),
// which is where the coarser, unfamiliar category set comes from. If we want
// this measure it should come from Lostarmour's own data, not from
// transcribing Rubikon's monthly summary of it: the summary is spotty
// (13 months, one missing, per-category detail only for 6 of them, three
// headline figures that are floors).
//
// It is also NOT a coarser version of the recap above. Both exist for
// Jan/Feb/Mar 2026, posted days apart, and disagree by ~4×:
//
//   recap   «Применение … по плану начальника Генерального Штаба»
//           — targets the unit CLAIMS to have engaged.   Jan 2026:  8 470
//   digest  «Количество ОПУБЛИКОВАННЫХ эпизодов … официальным каналом»
//           — strike videos the channel PUBLISHED.        Jan 2026:  2 152
//
// Published share is ~20–25% overall but ranges ~0.10 (dugouts) to ~0.95
// (tanks) within a single month — publication selection, not a coarser count.
// So it must never share an axis with the recap. Post 2551 prints both totals
// side by side: 280 000 targets hit vs 45 000 published episodes.
//
// Categories are COARSER aggregates of the recap's and live in their own
// namespace: `radar_comms` merges the recap's radar_ew + comms, `positions`
// merges deployment_points + fortifications + engineering_structures, `armour`
// merges afv_ifv + apc, `uav` merges uav + baba_yaga + fixed_wing_uav.
// Keys mirror scripts/rubikon/parse_digest.py's CATEGORY_ORDER.
export const RUBIKON_EPISODE_CATEGORY_KEYS = [
  "episodes_total",
  "uav",
  "ugv",
  "radar_comms",
  "personnel",
  "vehicles",
  "positions",
  "artillery",
  "towed_artillery",
  "spg",
  "armour",
  "tanks",
  "infrastructure",
  "vks_joint",
  "other",
] as const;
export type RubikonEpisodeCategoryKey = (typeof RUBIKON_EPISODE_CATEGORY_KEYS)[number];

export const RUBIKON_EPISODE_CATEGORY_LABELS: Record<RubikonEpisodeCategoryKey, string> = {
  episodes_total: "Published Episodes — Total",
  uav: "UAVs",
  ugv: "UGVs",
  radar_comms: "Radar / Comms / Surveillance",
  personnel: "Personnel",
  vehicles: "Vehicles",
  positions: "Deployment Points / Field Fortifications",
  artillery: "Artillery Systems",
  // Sep + Oct 2025 only — from Nov the unit reports one merged `artillery`
  // line, so these two stop rather than going to zero.
  towed_artillery: "Cannons, Howitzers",
  spg: "Self Propelled Artillery",
  armour: "Armoured Combat Vehicles",
  tanks: "Tanks",
  infrastructure: "Infrastructure",
  // Strikes flown jointly with the Russian Aerospace Forces — first broken
  // out in March 2026, and counted inside that month's headline total.
  vks_joint: "Joint Strikes with VKS",
  other: "Other Targets",
};

// The headline count; every other key is one line of the structure list, and
// where a breakdown exists its parts sum exactly to this.
export const RUBIKON_EPISODES_TOTAL_KEY = "episodes_total" satisfies RubikonEpisodeCategoryKey;

export type RubikonEpisodeKind = "published_total" | "published_episodes";

// One row per (period, category). `bound` is 'at_least' where the source says
// «превысило N» (a floor) rather than «составило N».
export interface RubikonEpisodeRow {
  period: string;
  category: RubikonEpisodeCategoryKey;
  kind: RubikonEpisodeKind;
  value: number;
  bound: "exact" | "at_least";
  raw_label: string | null;
  url: string;
  posted_at: string;
}

// ─── Mediazona (confirmed named deaths + probate estimate → mediazona.db) ──────
// Two independent weekly series; see scripts/mediazona/README.md.
//  • weekly_roles    — confirmed, individually-NAMED deaths by branch/role,
//    bucketed by date of death (so recent weeks are right-censored: not yet
//    identified). The source role columns are mutually exclusive and sum to
//    `total`; we group them into the buckets below for a 100%-normalised
//    composition chart. Grouping lives here so it can change without a re-ingest.
//  • weekly_estimate — documented (named) vs the probate-registry modelled total.
//    Two independent measures, NOT nested (estimate < documented in mid-2022).
//
// The roles themselves, and which group each is summed into, are defined once,
// in src/data/mediazonaRoles.json, shared with the ingest. Here: the groups.
export const MEDIAZONA_ROLE_GROUP_KEYS = [
  "infantry", "regular", "volunteers", "mobilized", "conscripts", "convicts", "pmc", "undetermined",
] as const;
export type MediazonaRoleGroupKey = (typeof MEDIAZONA_ROLE_GROUP_KEYS)[number];

// The raw weekly_roles columns, minus `total`, in the bundle's index order.
// Used to read + sum into groups.
export const MEDIAZONA_ROLE_COLS: readonly string[] = mediazonaRoles.roles.map((r) => r.col);

// label + stack colour, and the raw weekly_roles columns summed into the group
// (from mediazonaRoles.json). A fixed qualitative set, like the direction and
// missile-family palettes: the groups are named categories rather than a
// main/second series pair, so they don't follow the theme's blue/red series
// tokens. Order of MEDIAZONA_ROLE_GROUP_KEYS is the stack/legend order
// (bottom → top).
const MEDIAZONA_GROUP_STYLE: Record<MediazonaRoleGroupKey, { label: string; color: string }> = {
  infantry:     { label: "Riflemen / infantry",  color: "#4878d0" },
  regular:      { label: "Other regular forces", color: "#55a868" },
  volunteers:   { label: "Volunteers",           color: "#c8a14b" },
  mobilized:    { label: "Mobilized",            color: "#dd8452" },
  conscripts:   { label: "Conscripts",           color: "#64b5cd" },
  convicts:     { label: "Convicts",             color: "#c44e52" },
  pmc:          { label: "PMC (Wagner et al.)",  color: "#8172b3" },
  undetermined: { label: "Undetermined / other", color: "#8c8c8c" },
};
export const MEDIAZONA_ROLE_GROUPS = Object.fromEntries(
  MEDIAZONA_ROLE_GROUP_KEYS.map((k) => [k, {
    ...MEDIAZONA_GROUP_STYLE[k],
    cols: mediazonaRoles.roles.filter((r) => r.group === k).map((r) => r.col),
  }]),
) as Record<MediazonaRoleGroupKey, { label: string; color: string; cols: string[] }>;

export type MediazonaRolesRow = { week: string; total: number } & Record<MediazonaRoleGroupKey, number>;

export type MediazonaEstimateRow = {
  week: string;            // YYYY-MM-DD (week start)
  documented: number | null; // CSV `real`  — named/confirmed deaths
  estimate: number | null;   // CSV `rnd`   — probate-registry modelled total
};

// ─── RU Missile stocks (HUR/GUR disclosures → scripts/missile_stockpile/reports.json)
// Hand-curated, irregular (~2×/yr) Ukrainian-intelligence estimates of Russian
// missile stockpiles and monthly production. Read directly from JSON (prototype,
// no DB). Mirrors the shape of reports.json — see that file's _doc block.
// "derived" = a monthly figure WE computed from the source (e.g. an annual
// target ÷ months elapsed, or a % of a known target), not a number HUR stated
// directly — rendered with its own glyph so it's never mistaken for a disclosure.
// "suspended" = a source-stated production halt: a real 0/month (distinct from an
// absent type, which is a gap). value must be 0; on a log axis the marker is
// pinned to the floor since 0 has no position there.
export type MissileBound = "up_to" | "at_least" | "approx" | "exact" | "range" | "planned" | "derived" | "suspended";

export interface MissileMeasurement {
  type?: string;        // single canonical key …
  types?: string[];     // … or several, when one number lumps them (combined)
  combined?: boolean;
  raw_label: string;
  value: number;        // for bound=range this is the LOW end
  value_max?: number;   // high end when bound=range
  bound: MissileBound;
}

export interface MissileTypeMeta {
  name: string;
  designation: string;
  class: string;
  launch: string;
}

export interface MissileReport {
  as_of: string;        // date the figures describe
  as_of_precision: "day" | "mid_month" | "month";
  reported_at: string;  // date the estimate was disclosed
  source: {
    org: string;
    via: string;
    url?: string;
    local_file?: string;
    paywalled?: boolean; // primary url is behind a paywall — see secondary[] for the open re-reports carrying the figures
    secondary?: { via: string; url: string; covers?: string }[]; // outlets that re-reported the same disclosure; `covers` notes which part (e.g. "stockpiles" / "production")
    infographic?: string; // URL of a source infographic that carries the figures (kept for audit)
  };
  note?: string;
  stockpile: MissileMeasurement[];
  production_monthly: MissileMeasurement[];
}

export interface MissileDataset {
  missile_types: Record<string, MissileTypeMeta>;
  reports: MissileReport[];
}

// ─── Exchanges (hand-curated JSON: bodies, prisoners) ────────────────────────
// One record per exchange. Each side's count is as THAT side reported it;
// null means no figure is known, which is not 0 (Russia's one-way body
// transfers of June 2025 are real 0s). src/data/exchanges.ts does the
// arithmetic both datasets share.
export interface ExchangeSource {
  via: string;            // "RBC" | "Koord_shtab (Telegram)" | "mod_russia (Telegram)" | …
  url: string;
  published_at: string;
  covers: string[];       // which of the record's figures the source supports
  quote: string;          // verbatim, ellipses marking cuts
}

export interface ExchangeRecord {
  date: string;
  ua_received: number | null;  // returned to Ukraine
  ru_received: number | null;  // returned to Russia
  // "discrepancy" = sources disagree with each other on a stored figure.
  status: "confirmed" | "partial" | "discrepancy";
  sources: ExchangeSource[];
  notes?: string;
}

// ─── Body exchanges (hand-curated scripts/body_exchanges/exchanges.json) ─────
// Repatriations of fallen soldiers' bodies.
export interface BodyExchangeSource extends ExchangeSource {
  covers: ("ua_received" | "ru_received" | "date")[];
}

export interface BodyExchange extends ExchangeRecord {
  ua_reported_by: string | null;
  ru_reported_by: string | null;
  sources: BodyExchangeSource[];
}

export interface BodyExchangeDataset {
  exchanges: BodyExchange[];
}

// ─── Prisoner exchanges (hand-curated scripts/pow_exchanges/exchanges.json) ──
// One record per day people were returned — a multi-day deal (Istanbul 2025,
// Geneva 2026) is one record per stage, tied together by `deal`. Counts are
// people of any kind (soldiers and civilians), as each side reported them.
export interface PowExchange extends ExchangeRecord {
  // "exchange" = both sides handed people over; "release" = a one-way return
  // (the seriously wounded outside an exchange, a return via a third country).
  kind: "exchange" | "release";
  ua_received_civilians: number | null;  // of ua_received; null = not stated
  ru_received_civilians: number | null;  // of ru_received; null = not stated
  ua_reported_by: string | null;
  ru_reported_by: string | null;
  deal: string | null;      // the agreement a stage belongs to, e.g. "Istanbul 2025 · 1000 for 1000"
  mediator: string | null;  // "UAE", "USA", …, when announced
  // The Coordination HQ's own running count ("76-й обмін полоненими"), when
  // its post states one.
  koord_number: number | null;
}

export interface PowExchangeDataset {
  exchanges: PowExchange[];
}

// ─── CIT civilian casualties (Telegram @CIT_shellings → cit-civilians.db) ─────
// Civilian killed/injured on BOTH sides, compiled daily by the Conflict
// Intelligence Team over a 20:00–20:00 MSK window. See
// scripts/cit_civilians/README.md.
//
// THE CHARTED SERIES IS THE POST'S OWN HEADLINE (`reports.stated_*`, view
// `daily_stated`) — one fixed closing sentence that parses on ~96% of posts.
// The per-region rows are a secondary breakdown that agrees with that headline
// on ~56% of posts across the archive, so they get their own chart and their
// own caveat, and never feed the daily series.
export const CIT_METRIC_KEYS = ["killed", "injured"] as const;
export type CitMetricKey = (typeof CIT_METRIC_KEYS)[number];

export const CIT_METRIC_LABELS: Record<CitMetricKey, string> = {
  killed: "Civilians killed",
  injured: "Civilians injured",
};

export type CitDailyRow = {
  date: string;          // YYYY-MM-DD — the day this row is charted on
  // The report's own end date. Equals `date` on a weekday report; on a weekend
  // one it is the later of the two days the 48-hour post covers, which is what
  // lets a chart name the pair it was spread across.
  report_date: string;
  is_today: boolean;
  // 1 for a weekday report, 2 for a weekend one — CIT publishes Sat+Sun as a
  // single 48-hour post. A 2-day figure spread across its two days is an
  // average, not a measurement, so the hook marks those points.
  window_days: number;
  // Did the post's own region breakdown add up to its headline? Null when the
  // post predates the closing-total format (2023). Affects only how much the
  // region charts can be trusted for that day.
  reconciled: boolean | null;
} & Record<CitMetricKey, number | null>;

// Per series, plus `all` — killed + injured, what the stacked chart's median
// line is drawn at.
export type CitGlobalStats = Record<CitMetricKey | "all", Stat>;

export type CitMonthlyRow = {
  date: string;          // "YYYY-MM"
  is_current_month: boolean;
  projection_day: number | null;
  projection_days_in_month: number | null;
  projection_partial_day?: boolean;
  // Days in the month actually covered by a report, so a partial month is
  // visible as such rather than reading as a quiet one.
  covered_days: number;
} & Record<CitMetricKey, number | null> & Partial<Record<`${CitMetricKey | "total"}_${"daily_median" | "days"}`, number>>;

// One region's share of the casualties in a period, from the breakdown rows.
// Occupied and government-held parts of the same oblast are separate entries —
// they are different places with different casualty profiles.
export interface CitRegionRow {
  region_key: string;
  occupied: boolean | null;
  country: string | null;   // 'UA' | 'RU' | null when the region is unrecognised
  killed: number;
  injured: number;
}

// Display names for the region slugs the CIT ingest emits (parse.py `_SLUGS`).
// Anything not listed falls back to a title-cased slug, so a region CIT reports
// for the first time still renders rather than disappearing.
export const CIT_REGION_LABELS: Record<string, string> = {
  kyiv: "Kyiv", kharkiv: "Kharkiv", donetsk: "Donetsk", luhansk: "Luhansk",
  zaporizhzhia: "Zaporizhzhia", kherson: "Kherson", dnipropetrovsk: "Dnipropetrovsk",
  sumy: "Sumy", chernihiv: "Chernihiv", odesa: "Odesa", mykolaiv: "Mykolaiv",
  poltava: "Poltava", crimea: "Crimea", sevastopol: "Sevastopol",
  kirovohrad: "Kirovohrad", zhitomir: "Zhytomyr", cherkas: "Cherkasy",
  khmelnitsk: "Khmelnytskyi", vinnitsk: "Vinnytsia", volyn: "Volyn",
  rovnen: "Rivne", ternopol: "Ternopil", lvov: "Lviv",
  "ivano-frankov": "Ivano-Frankivsk", zakarpat: "Zakarpattia",
  chernovitsk: "Chernivtsi",

  belgorod: "Belgorod", kursk: "Kursk", bryansk: "Bryansk", rostov: "Rostov",
  voronezh: "Voronezh", krasnodar: "Krasnodar", moskov: "Moscow",
  leninhrad: "Leningrad", novhorod: "Novgorod", nizhehorod: "Nizhny Novgorod",
  volhohrad: "Volgograd", saratov: "Saratov", samar: "Samara",
  astrakhan: "Astrakhan", riazan: "Ryazan", tul: "Tula", tver: "Tver",
  kaluzh: "Kaluga", orlov: "Oryol", lipetsk: "Lipetsk", tambov: "Tambov",
  penzen: "Penza", ulianov: "Ulyanovsk", vladimir: "Vladimir",
  iaroslav: "Yaroslavl", smolen: "Smolensk", sverdlov: "Sverdlovsk",
  perm: "Perm", stavropol: "Stavropol", tatarstan: "Tatarstan",
  bashkortostan: "Bashkortostan", chuvashia: "Chuvashia",
  chuvashiia: "Chuvashia", udmurtia: "Udmurtia", chechnya: "Chechnya",
  mordovia: "Mordovia", dagestan: "Dagestan", dahestan: "Dagestan",
  adyheia: "Adygea", ingushetia: "Ingushetia", inhushetiia: "Ingushetia",
  "north-ossetia": "North Ossetia",

  unknown: "Unattributed",
};

// How closely the per-region breakdown tracks each post's own headline. Three
// numbers rather than one: the strict "both columns exact" test is the harsh
// one, and quoting it alone understates a breakdown that is accurate to about a
// percent in aggregate.
export interface CitReconciliation {
  reports: number;          // posts carrying a closing total to check against
  bothExact: number;        // killed AND injured matched exactly
  killedExact: number;      // the killed column matched exactly
  killedDriftPct: number;   // (parsed − stated) / stated, across the archive
  injuredDriftPct: number;
}

// Casualties (killed + injured together) for one month, split by which side
// controls the territory they happened in. Bucketed by the report's window end
// date, the same key the monthly headline charts use.
//
// `ruControlled` is `occupiedUkraine + russia`, and the two are carried
// separately as well because they are near-equal halves of it — folding them
// into one number without saying so would hide that.
export interface CitTerritoryRow {
  date: string;              // "YYYY-MM", or "YYYY-MM-DD" on the daily page
  uaControlled: number;
  ruControlled: number;
  occupiedUkraine: number;
  russia: number;
  // Casualties in a region the parser did not recognise (~1% of the archive).
  // Excluded from both bands so they can't silently inflate one.
  unattributed: number;
  // The same parts split into killed and injured, for the tooltip — the bars
  // draw only the sums above.
  outcomes: CitOutcomes;
  // Monthly only, on a month still being reported: both bands' end-of-month
  // projection (projectCitMonth), and `projectedGap` the part of it still to
  // come, which the chart stacks on top.
  projection?: { total: number; coveredDays: number; daysInMonth: number };
  projectedGap?: number;
  // Monthly only: the month's median day per band and part, and for the two
  // bands' sum (utils/dailyMedian).
  dailyMedian?: Partial<Record<"total" | "uaControlled" | "ruControlled" | "occupiedUkraine" | "russia", number>>;
}

// Where a casualty row falls by controlling side. Russian-controlled is
// occupiedUkraine + russia; it is derived, never stored.
export const CIT_TERRITORY_PARTS = ["uaControlled", "occupiedUkraine", "russia", "unattributed"] as const;
export type CitTerritoryPart = (typeof CIT_TERRITORY_PARTS)[number];
export interface CitKilledInjured { killed: number; injured: number }
export type CitOutcomes = Record<CitTerritoryPart, CitKilledInjured>;

// One calendar day of the same split. A weekend report covers two days and is
// spread over them at half its figures each (`window_days = 2`, never in the
// DB — see utils/citTerritory.ts); a day no report covers is a gap, with every
// figure null, so it draws as nothing rather than as a quiet zero.
export interface CitTerritoryDailyRow {
  date: string;              // "YYYY-MM-DD"
  report_date: string | null;
  window_days: number;
  uaControlled: number | null;
  ruControlled: number | null;
  occupiedUkraine: number | null;
  russia: number | null;
  unattributed: number | null;
  outcomes: CitOutcomes | null;
}
