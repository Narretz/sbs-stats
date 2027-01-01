# sbs-stats

A static dashboard of Russia–Ukraine war statistics. React 19 + Vite 8 +
TypeScript frontend, deployed to GitHub Pages. There is **no application
backend**: each dataset is snapshotted into a SQLite file by a Python ingest
script (run in CI), uploaded to Cloudflare R2, and read directly in the browser
via sql.js / sql.js-httpvfs.

## Datasets (views)

| View (picker name, from `SITES` in `src/types/index.ts`) | Site key | Source | Pipeline |
|---|---|---|---|
| RU LOSSES & UA COMBAT STATS - SBS | `sbs` | sbs-group.army public API | [`scripts/sbs/`](scripts/sbs/README.md) → `sbs.db` |
| SBS SUB-UNITS | (SBS monthly filter · compare column · `sbs-unit.*` metrics) | sbs-group.army public API, per subdivision | [`scripts/sbs_units/`](scripts/sbs_units/README.md) → `sbs-units.db` |
| RU ATTACKS & UA COMBAT STATS - GSUA | `ru-attacks-gsua` | Ukrainian General Staff operational reports (Telegram) | [`scripts/gsua/`](scripts/gsua/README.md) → `ru-attacks-gsua.db` |
| RU LOSSES - GSUA | `ru-losses-gsua` | Ukrainian General Staff national totals (PetroIvaniuk dataset) | [`scripts/ru_losses/`](scripts/ru_losses/README.md) → `ru-losses-gsua-petroivaniuk.db` |
| UA LOSSES - RU MoD | `ua-losses-ru-mod-john-felix` | RU MoD claimed Ukrainian losses, John Felix's hand-compiled Google Sheet | [`scripts/ua_losses_ru_mod/`](scripts/ua_losses_ru_mod/README.md) → `ua-losses-ru-mod-john-felix.db` |
| UA UAV ATTACKS AD REPORTS - RU MoD | `ru-airdef-mod` | Russian MoD air-defense claims (Telegram) | [`scripts/ru_mod/`](scripts/ru_mod/README.md) → `ru-mod-ad.db` |
| RU MISSILE & UAV ATTACKS - GSUA / UA Air Command | `ru-air-attacks-gsua` | UA Air Force Command + General Staff strike reports (piterfm / Kaggle) | [`scripts/missile_attacks/`](scripts/missile_attacks/README.md) → `ru-air-attacks-gsua.db` |
| RU LOSSES - SBU Alfa | `sbu-alfa` | SBU's monthly recap of Centre of Special Operations «А» (Telegram post or ssu.gov.ua press release) | [`scripts/sbu_alfa/`](scripts/sbu_alfa/README.md) → `sbu-alfa.db` |
| UA LOSSES & RU COMBAT STATS - Rubikon | `rubikon` | Центр «Рубикон» (RU UAV unit) monthly Telegram recap | [`scripts/rubikon/`](scripts/rubikon/README.md) → `rubikon.db` |
| RU PERSONNEL LOSSES - Mediazona | `mediazona` | Mediazona + Meduza confirmed named deaths + probate-registry estimate (CSV exports) | [`scripts/mediazona/`](scripts/mediazona/README.md) → `mediazona.db` |
| CIV CASUALTIES - CIT | `cit-civilians` | Conflict Intelligence Team daily 20:00–20:00 MSK casualty summaries (Telegram) | [`scripts/cit_civilians/`](scripts/cit_civilians/README.md) → `cit-civilians.db` |
| RU MISSILE & UAV ATTACKS - President UA | `zelensky-weekly` | President of Ukraine's weekly strike tally (Telegram): drones / guided bombs (KAB) / missiles | [`scripts/zelensky_weekly/`](scripts/zelensky_weekly/README.md) → `zelensky-weekly.db` |
| UA+RU BODY EXCHANGES - Koord. HQ / RBC | `body-exchanges` | Ukraine's Coordination HQ for POWs (Telegram) + Russian officials via RBC, hand-curated | [`scripts/body_exchanges/`](scripts/body_exchanges/README.md) → `exchanges.json`, bundled at build time (no DB) |
| UA+RU POW EXCHANGES - Koord. HQ / RU MoD | `pow-exchanges` | Ukraine's Coordination HQ for POWs + Russian MoD (Telegram), hand-curated | [`scripts/pow_exchanges/`](scripts/pow_exchanges/README.md) → `exchanges.json`, bundled at build time (no DB) |

The sheet behind UA LOSSES - RU MoD has no licence. CI backs it up to R2, and
displaying it is a build-time switch, `SHOW_UA_LOSSES_RU_MOD` (on in
`.env.development`; in production, the deploy workflow passes the repo variable
`vars.SHOW_UA_LOSSES_RU_MOD`; off in e2e): without it the dataset's one
import, `@/sites/uaLossesRuMod`, resolves to an empty stub and its code is not
in the bundle. Import its code only through there, or it leaks back in. See
[`scripts/ua_losses_ru_mod/`](scripts/ua_losses_ru_mod/README.md).

[`DATASETS.md`](DATASETS.md) tracks source research, recency, and candidate
datasets for future views.

Not a view of its own: **front-line weather**
([`scripts/weather/`](scripts/weather/README.md) → `weather.db`, app copy
`weather.app.db`) is Open-Meteo model data per GSUA direction, shown as a strip
above the charts on the SBS hourly page and every daily page
(`components/WeatherStripHourly.tsx` / `WeatherStripDaily.tsx` on the generic
`WeatherStripGrid.tsx`) — opt-in under Show more, and not fetched while
off — plus a CLI report.
Only the weather is stored; the drone ratings are derived in code from
thresholds in `src/data/weatherRules.json`, shared by `scripts/weather/assess.py`
and `src/utils/weatherRating.ts` — `src/data/weatherRatingCases.json` runs
against both, so change the rule on one side and both suites say so.

Not a view either, and not displayed yet: **war events**
([`scripts/events/`](scripts/events/README.md) → `events.json`), a hand-curated
list of noteworthy events (ceasefires so far) to annotate the charts with.

## Architecture

- **Frontend** (`src/`): one `useDatabase*` hook per dataset
  (`src/hooks/`), recharts-based chart components (`src/components/`), pages in
  `src/pages/`. Site keys / labels / metric lists live in `src/types/index.ts`.
  Every chart card is deep-linkable: `ChartCardTitle` slugifies its title into
  the card's `id` (`utils/chartAnchor.ts`), so `?site=rubikon&page=monthly#mortars`
  opens scrolled to that chart. The browser can't do this itself — charts only
  exist once the DB has loaded — so `useChartHashScroll` (called from
  `PageScaffold`) polls for the target and scrolls twice, the second time after
  recharts has sized its containers. The hover "#" affordance is CSS generated
  content, deliberately: as a real element it lands in the title's textContent
  and breaks `getByText(title, { exact: true })`.
- **Share link**: "Copy link" (`components/ShareLinkButton.tsx`) — last inside
  a page's Show more (`components/MoreControls.tsx`, whose open state is a
  localStorage preference), on its own where Show more would hold nothing
  else, in plain view on the compare and missiles pages — copies the route
  plus only the params the page on screen reads (`utils/shareLink.ts`). A page knows its
  params because whatever reads one from the URL registers it while mounted —
  `useShareParams("days", …)`. **A new URL param needs that call next to its
  reader**, or share links silently drop it.
- **SBS sub-units are a refinement of the `sbs` source, not a source of their
  own.** A unit publishes exactly the grouping's counters, so its rows ARE
  `MonthlyRow` and every chart, target label and compare row mapping applies
  unchanged. The consequence: an `sbs` column/metric no longer determines its
  own data, the unit does.
- **Combined charts have three grains**: daily, weekly, monthly (`charts=`
  spec `d`/`w`/`m`). Weekly has no query of its own for the daily sources —
  `fetchCombinedWeekly` asks each for the window's days and sums them into
  Monday–Sunday weeks (`utils/weekRange.ts aggregateWeekly`), which is how all
  of them except SBS build their monthly figure too (SBS's month is the API's
  own period total, so an SBS week need not reconcile with it). A week with no
  figure on any day is a gap, a week summed from fewer days than it has had
  carries a "may be undercounted" note, and the week in progress is marked
  partial. The President's tally (`zelensky.*`) is the one source with no daily
  figure — it is why the grain exists. Its monthly grain is built from the
  weeks, each week's daily average summed over a month's days
  (`utils/zelenskyWeekly.ts toMonthlyDataset`, shared with its own monthly page).
- **Color**: `src/theme.ts` is the single source of truth — chrome tokens plus
  the chart-series tokens (`series1` blue = the main series of any chart,
  `series2` red = a second series drawn against it). `ThemeProvider` publishes
  the active theme onto `<html>` as CSS variables (`--color-bg-alt`, …), which
  `src/styles/theme.css` — a real stylesheet, imported from `main.tsx` — reads;
  recharts and inline styles take the same values off the `Theme` object via
  `useTheme()`. `src/chartColors.ts` maps chart roles (`damaged`, `barCurrent`,
  `maxReference`, …) onto those tokens, so recoloring a chart is one line there
  rather than a grep across components. The exceptions are the qualitative
  palettes, deliberately theme-independent: `QUALITATIVE_PALETTE` (GSUA
  directions + home-page metric charts), the HUR missile family palette
  (`components/missilePalette.ts`) and the Mediazona role groups
  (`types/index.ts`).
- **Data flow**: ingest script (Python, mostly stdlib) → SQLite → R2 (bucket
  `russia-ukraine-war`, public `pub-de9836bbd1a14affa2ecd7e998df13a2.r2.dev`).
  Production DB URLs are in `.env.production`. Small DBs are fetched whole via
  sql.js; the large GSUA attacks DB is range-fetched via sql.js-httpvfs.
- **Storage model**: the scraped datasets are **append-only / edit-versioned** —
  a row is never overwritten; an edit/correction inserts a new row keyed by an
  ingest timestamp (`scraped_at`), and reads resolve the latest version. See the
  per-script READMEs for details.

## Tests

Three frontend tiers, split by what a case actually needs, plus the Python
ingest tests.

### Unit tests
Rules — arithmetic, SQL, a codec, a label.

- `src/**/*.test.ts` (vitest, `npm test`). Logic living in a component's
  `useMemo` or a hook's `useCallback` is lifted into a plain module first.
  Examples: the homepage's `charts=` codec (`src/home/charts.ts`), the compare
  registry's value arithmetic, the date/window helpers, the EoD projection.
  Plain Node, no DOM, sub-second, so edge cases (delimiters in a name, a
  malformed spec, a settled day) cost a line each. A new pure helper belongs
  here.

### Browser tests
One component's own behaviour or layout — a control, a chart's tooltip, a CSS
rule, a container query.

- `src/**/*.browser.test.tsx` (vitest browser mode, `npm run test:browser`):
  one component mounted on its own, on synthetic props, in a real Chromium:
  stepping and clamping, the live state, a debounce, where a popover opens,
  what a hovered chart's tooltip lists. Real layout, so placement and focus
  can be measured; no page, no DB, no build, so a case costs ~100 ms against
  ~1.5 s in e2e. A new component's behaviour belongs here; how a page wires
  it up (the URL, the window it drives) stays in e2e.

### E2E tests
Wiring — real rows reaching the screen, the URL and history, navigation, a page
deciding what to show.

- `e2e/` (Playwright, `npm run test:e2e`): everything that needs the real
  thing — pages showing the right content in context, DB loading, network,
  charts sizing themselves inside a page, an IntersectionObserver, the history
  stack, navigation. One case per wiring path.
  Uses synthetic fixtures, never `data/*.db`. Runs against an `e2e`-mode
  **build** served by `vite preview` (fixture DBs via a preview middleware in
  `vite.config.ts`), not the dev server — every test opens a fresh browser
  context. A dataset with no fixture fails to load there rather than quietly
  reading `data/`. Reach for it when the question is "does this reach the
  screen", not "is this the right number".
- A wiring bug is a right function handed the wrong input, which no lower tier
  sees. The compare page's "Only in" rows once read `snapshots[entity]`, the
  whole entity's data, instead of `snapshotFor(column)`, so a sub-unit column
  showed the grouping's figure: plausible, and every helper's tests green. Only
  a page with a sub-unit column beside the grouping's catches it
  (`e2e/compare-sbs-units.spec.ts`).

### Ingest tests (Python)

- `scripts/*/test_ingest.py`: ingest tests for scripts that parse data from
  unstructured sources. Must always be run and updated when the parser is
  changed. Run them with `bash scripts/test_python.sh`, which runs
  **one pytest process per dataset directory**.

Most features split across the three frontend tiers: the rule in unit, the
component in browser, one e2e case that they meet on a page. An e2e test
sweeping the cursor to read a tooltip is a sign its subject belongs a tier
down. How to write each tier, its gotchas, and how to prove a moved test still
guards: [TESTING.md](TESTING.md).


## CI / deploy

The workflows, when each runs, how a parser fix reaches the data, what gets
uploaded and how findings surface: **[CI.md](CI.md)**. What is particular to
one ingest — its window, its inputs, its quirks — is in its README. The rules
that bite when changing code:

- **A parser fix: re-scrape or reparse.** A post the parser *dropped* was never
  stored, so only a re-scrape (the workflow's widen input) recovers it; one it
  *misread* is stored, and a re-scrape re-ingests identical text — only a
  reparse fixes it. Know which before dispatching anything.
- **Hourly or time-critical schedules go through the Cloudflare cron Worker**
  (`cloudflare/worker.ts` `dispatchesFor()`), not a workflow `schedule:` —
  GitHub's scheduler runs late and drops runs. Rule and details in
  [CI.md](CI.md#the-cron-worker).
- **A workflow's DB download goes through `scripts/r2_get_db.py`** , never
  `continue-on-error` or `|| echo`: a job that carries on past a failed
  download uploads an empty DB's worth of rows over the history. Uploads go
  through `scripts/r2_put_db.py`; `wrangler r2 object` can't use the
  bucket-scoped token. Details in [CI.md](CI.md#uploads).
- **Uploads are gated on `changed=`** where the ingest can tell — a new ingest
  should write it to `$GITHUB_OUTPUT` too, rather than overwrite a live R2
  object on every run.
- `python-tests.yml` and `node-tests.yml` run the Python suites and
  lint + vitest on push and PR; Playwright runs only in the pre-push hook.
- A daily Claude Code routine triages CI annotations
  (`.claude/skills/ci-triage/`): it fixes from the repo alone and must not
  ingest, reparse or mutate a dataset.

## Common commands

```sh
npm run dev          # local dev server (Vite, port from vite.config.ts)
npm run build        # production build → dist/
npm run lint         # eslint, zero-warnings
npm test             # vitest unit tests (src/**/*.test.ts) — fast, no browser
npm run test:watch   # the same, in watch mode
npm run test:browser # component tests (src/**/*.browser.test.tsx) in Chromium — seconds
npm run test:e2e     # Playwright e2e (uses .env.e2e fixture DBs).
# Only run e2e tests that directly cover the area you are working in —
# `.githooks/pre-push` runs the whole suite (plus `npm test` and `test:browser`) on every push,
# which is where the full sweep belongs. `git push --no-verify`, or
# SKIP_TESTS=1, skips it. `npm install` points core.hooksPath at .githooks;
# a hooksPath somebody has deliberately set elsewhere is left alone.

# Screenshot the compare page on the PRODUCTION DBs in data/ (starts its own
# dev server; --text/--zoom/--theme/--scope/--full, see the file's header comment):
node scripts/screenshot_compare.mjs sbu-alfa:2026-07 sbu-alfa:2026-08

# What CI reported lately — failed steps plus every ingest annotation, grouped
# and deduped into one screenful. The daily triage routine's input; also the
# fastest way to answer "did last night's scrapes find anything". main only,
# since that is where every scheduled ingest runs; --all-branches to widen.
python3 scripts/ci_digest.py --hours 48

bash scripts/test_python.sh          # every ingest test suite (one pytest per dir)
bash scripts/test_python.sh scripts/rubikon   # …or just one

bash scripts/fetch_prod_dbs.sh sbs rubikon   # just these DBs (exact names)

# Python ingest scripts: see each scripts/<x>/README.md
pip install -r scripts/requirements.txt   # the devcontainer does this on create
bash scripts/setup_env.sh                 # npm + pip bootstrap for a fresh container

# npm's postinstall: copies sql.js + sql.js-httpvfs into public/vendor/ and
# points core.hooksPath at .githooks. Run it by hand wherever postinstall
# didn't — a new worktree or clone under `ignore-scripts=true` — and after
# upgrading either package. Without it every DB load fails ("Failed to load
# sql.js script"), and the whole e2e suite times out rather than failing fast.
node scripts/setup-dev.cjs
```

## Conventions

- Python ingest scripts prefer the **stdlib** (the Telegram-web and API-free
  paths have no pip deps); `telethon` / `playwright` are imported lazily so the
  default paths run without them.
- All dates are reconciled to **Kyiv** (GSUA/SBS) or **MSK** (RU MoD) local time —
  see the per-script date models. `scraped_at` is always UTC.
- **Diagnostics go through `scripts/ingest_log.py`.** `get_logger("<dataset>")`
  logs to stderr as usual and, when `$INGEST_LOG` is set (CI only), also
  appends each WARNING to a JSONL sink; the job's last step runs
  `scripts/annotate_log.py`, which dedupes, caps and turns them into GitHub
  annotations plus a job-summary table. So a finding is raised once, at the
  place that found it, and surfaces the same way for every dataset — never
  hand-roll a `print("::warning …")`. Use `ann(title=…)` to group a finding in
  the UI and `ann(level="notice")` for advisory ones. A finding **about source
  text** quotes it with `excerpt(text)` — so that it is potentially actionable
  even if you don't have the raw text that only exists in the authoritative
  `<name>.db` on R2. Checks that need the whole table rather than one record,
  are in a `check_db.py` next to the ingest.
- All DBs under `data/` are gitignored and pulled from R2 (see
  `scripts/fetch_prod_dbs.sh`, which reads URLs from `.env.production`). In
  dev, `data/*.db` is served by a vite middleware directly from the project
  root; in production the frontend reads from R2 via `VITE_*_DB_URL` env
  vars. Small DBs are fetched whole via sql.js; larger ones (GSUA attacks)
  are range-fetched via sql.js-httpvfs.
- **GSUA, RU MoD, CIT and Mediazona publish two objects each**: the
  authoritative `<name>.db` carrying the raw post text (Mediazona: every
  release's version of every week), and a stripped `<name>.app.db` (Mediazona:
  only each week's latest version, `scripts/mediazona/app_db.sql`) that
  the frontend reads in production, built in CI by `scripts/build_app_db.py`
  (details in [CI.md](CI.md) and each README). `fetch_prod_dbs.sh` downloads
  both. **GSUA and RU MoD read the app copy in dev too**, so local range-fetch
  behaviour matches the deployed site — and there they drift **locally**: a
  reparse or ingest rewrites `<name>.db` and leaves the app copy alone, so dev
  keeps serving the old rows while the file they came from looks correct.
  Rebuild it with `scripts/build_app_db.py` (the command is in
  `fetch_prod_dbs.sh`) — not by re-running the fetch, which would overwrite the
  reparse with R2's copy. GSUA's app copy carries derived tables
  (`scripts/gsua/app_db.sql`) whose monthly ones must match their live SQL in
  `src/utils/gsuaSql.ts` — `gsuaSql.test.ts` holds them to it; change one,
  change both. **CIT and Mediazona read the full DB in dev**, deliberately: each is a whole
  fetch, not a range fetch, so the app copy changes only the download size and
  using it locally would buy that same staleness trap for nothing. **Weather**
  publishes a pair too, but its app copy is a different schema (one compact
  `app_hourly` table, `scripts/weather/app_db.sql`), so dev has to read
  `data/weather.app.db` — after a local ingest, rebuild it with
  `build_app_db.py` (command in scripts/weather/README.md).
