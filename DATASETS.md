# Candidate datasets for new views

Research compiled 2026-05-25, refreshed 2026-06-24 (added §5 lostarmour, updated
§1 with mod.gov.ua supplement, §2/§3 to reflect since-shipped wiring); refreshed
2026-08-19 (§5 UALosses: ingest + combined-charts wiring built, not productionized). Recency
verified via GitHub `pushed_at` / Kaggle versions / live API responses on that
date. We currently ingest: SBS, GSUA per-direction combat, RU losses
(PetroIvaniuk + mod.gov.ua), RU MoD air-defense, RU missile/UAV attacks
(piterfm), SBU Alfa, Rubikon, Mediazona, and RU missile stockpiles (HUR prototype).

Legend: **LIVE** = updated within the last few days · **STALE** = not updated · **GAP** = no
off-the-shelf dataset, would need our own scraper.

---

## 1. National GSUA totals (personnel & equipment losses)

### PetroIvaniuk/2022-Ukraine-Russia-War-Dataset — LIVE — ✅ INTEGRATED (site "ru-losses-gsua")
Pipeline: scripts/ru_losses/ingest.py → ru-losses-gsua-petroivaniuk.db → R2 (workflow
update-ru-losses-db.yml; workflow downloads current DB first, so it appends).
Frontend: snapshot-only, no API fallback; tiny DB fetched whole via sql.js
(useDatabaseRuLosses). Views: Daily + Monthly.
Storage model: APPEND-ONLY, like the GSUA `posts` table. `daily_losses` keyed by
(date, scraped_at); each run inserts a new row only when a date's values differ
from the latest stored version (or it's a new date). Build aborts (skipping
upload) if < 365 days parsed or fewer dates than already stored.
- Repo: https://github.com/PetroIvaniuk/2022-Ukraine-Russia-War-Dataset · MIT · pushed daily.
- No REST API — fetch two raw JSON files: `data/russia_losses_equipment.json` +
  `data/russia_losses_personnel.json` (plus an Oryx-derived file + a documentary
  correction file we do NOT apply). De-facto upstream standard (CSIS/ISW build on it).
- **CUMULATIVE** war-to-date totals, one record/day → we diff consecutive days to per-day
  increments. Corrections are already baked into the totals (they decrease on correction
  dates), so diffing passes them through; the correction JSON is documentary only.
- Tracks (mapped → our keys): personnel, tank→tanks, APC→apv, field artillery→artillery,
  MRL→mlrs, anti-aircraft warfare→aaws, aircraft, helicopter→helicopters, drone→uav,
  vehicles and fuel tanks→vehicles, naval ship→boats, special equipment→se,
  cruise missiles→missiles, **ground robotic systems→ugs** (the reason for the switch,
  cumulative from 2026-05-03), POW→captive (data only through 2022-04-27 — GS stopped
  reporting POWs). Ignored: submarines (flat-zero), greatest losses direction (text),
  early-war military auto / fuel tank / mobile SRBM system.
- Date model: store `date` = loss day (report day − 1, matches old source) +
  `reported_at` = GS report day. `check_drift` flags any unmapped source key in CI.

> **Switched from russian-casualties.in.ua (2026-05).** That source never added the GS's
> new unmanned-ground-systems category and is an anonymous site with no contact / no CDN
> caching. PetroIvaniuk carries `ugs`, is a named MIT repo with 4y of history, and is a
> strict superset of the columns we tracked. Cost of the switch: it's cumulative (we diff)
> and labels dates one day later (we shift −1). Validated: 1517/1552 days identical to the
> old source. **lod-db/orc-losses** (https://github.com/lod-db/orc-losses, MIT) remains a
> clean daily-JSON fallback, but lacks the UGS column.

### mod.gov.ua MoD-page supplement — LIVE — ✅ INTEGRATED (freshness fallback for §1)
- https://mod.gov.ua/en/news/total-russian-combat-losses-in-ukraine-as-of-{month}-{day}-{year}
  (e.g. `…as-of-june-21-2026`). English page, SSR'd Next.js, every metric in a clean
  `<li>label ‒ cumulative (+Δ);</li>` bullet plus a standalone "approximately N (+M) persons."
  for the personnel line.
- **Role:** Petro publishes ~1 day after the loss day, so a CI run that fires before his
  daily push sees the latest stored loss-day at today−2. mod.gov.ua republishes the same
  GS numbers a few hours earlier, so fetching it for any loss-day strictly after Petro's
  latest closes that 1–2 day freshness gap. Petro stays authoritative for history; the
  supplement only fills the tail.
- **Pipeline:** `scripts/ru_losses/mod_gov_ua.py` (parser) → `ingest.py` calls
  `fetch_supplement(latest_petro_loss_day, today)` after the Petro fetch, merges the
  resulting rows into the build pipeline before the floor check. Opt out with
  `--no-mod-supplement`. Pre-flight probe `scripts/ru_losses/probe_mod_gov_ua.py` verified
  MoD's `(+Δ)` values match Petro's per-day diffs byte-for-byte on overlapping loss-days.
- **Convention:** URL date = report-publish day; loss day = URL−1 (matches Petro's
  REPORT_TO_LOSS_DAY = −1 shift). MoD's `(+Δ)` per metric goes directly into our
  daily-Δ row.
- **Caveats:** URL pattern verified stable for recent dates only — single-digit days are
  NOT zero-padded (`may-1-2026` works, `may-01-2026` 404s). Submarines / POW omitted (parity
  with our existing schema). Format is hand-edited so label drift is possible; the parser
  raises if no recognised bullet is found rather than silently inserting an empty row.

---

## 2. Ukrainian air defense — Russian aerial attacks launched vs intercepted (TOP INTEREST)

### piterfm "Massive Missile Attacks on Ukraine" (Kaggle) — LIVE — ✅ INTEGRATED (site "ru-air-attacks-gsua")
- https://www.kaggle.com/datasets/piterfm/massive-missile-attacks-on-ukraine
- The only good machine-readable option. Solves the image-extraction problem (already digitized
  from the Air Force's posts at Telegram channel "kpszsu").
- Long-format CSV: one row per weapon model per attack with `launched` / `destroyed`, broken down
  by type (Shahed-136/131, Kh-101, Kalibr, Iskander, Kinzhal, S-300/400, etc.).
  Files: `missile_attacks_daily.csv` (~21 cols) + `missile_and_uav.csv` (weapon reference).
- Since Oct 2022, still actively versioned (~v116+). License: attribution-required (credit
  piterfm / UA Air Force on the view).
- Parse: easy — pivot by date + model. Closest in spirit to our existing SBS/GSUA work.
- **Pipeline:** scripts/missile_attacks/ingest.py → ru-air-attacks-gsua.db → R2
  (workflow update-missile-attacks-db.yml; downloads current DB first, so it appends).
  Named as the Ukrainian-side mirror of ru-mod-ad.db (ru-mod-ad = UA launches at RU + RU
  intercepts; ru-air-attacks-gsua = RU launches at UA + UA intercepts). Frontend wired as
  site key `ru-air-attacks-gsua` (RuAirAttacksDailyPage + monthly). DB is small → fetched
  whole via sql.js.
- **Data access:** Kaggle-ONLY — no GitHub mirror (piterfm's GitHub dataset repo holds only the
  losses JSON; his dashboard repo is stale since 2024-11). The Kaggle API gates downloads behind a
  FREE account token: ingest.py pulls the dataset zip over HTTP Basic auth using the KAGGLE_USERNAME
  / KAGGLE_KEY secrets (the two fields from kaggle.json). `--csv <path>` ingests a local file for
  testing without credentials.
- **Storage model:** APPEND-ONLY & versioned-on-edit (like ru_mod/ru_losses). Each row is one
  report line, keyed by (time_start, time_end, model, launch_place, target, source, scraped_at).
  `source` (the originating UA Air Force / regional-command post) is the disambiguator — same-day
  reports of the same model+target from different commands differ only by source; without it the
  natural key collides (verified against the live 3728-row file: 6 colliding keys → 0 once source
  is added). NB the `model` column can BUNDLE types (e.g. "X-101/X-555 and Kalibr and Iskander-K"),
  so daily_by_model groups by the bundled string; a true per-type breakdown would need to split on
  " and " in the query layer.
  piterfm edits historical rows in place across whole-file Kaggle versions, so each run re-downloads
  the latest CSV and inserts a NEW row tagged `scraped_at` only when a value changed (or the key is
  new). Nothing is overwritten; frontend reads the latest scraped_at per key. We use `scraped_at`,
  NOT `snapshot_at` (which in the GSUA schema means the source's own "as of" timestamp).
  Grain stays as-is; the filename says "daily" but it is NOT a daily aggregate — daily volume is
  aggregated in the query layer (`daily_totals` / `daily_by_model` views, GROUP BY date(time_start),
  so a cross-midnight overnight strike counts to its start date). Build aborts (skipping upload) on a
  row-count floor (1000), a shrinking key set, or CSV header drift.

### President's weekly strike tally (@V_Zelenskiy_official) — LIVE — ✅ INTEGRATED (site "zelensky-weekly", weekly page)
- https://t.me/s/V_Zelenskiy_official. Most Sundays one sentence gives the week's Russian
  **strike drones / guided aerial bombs (КАБ) / missiles**, rounded and hedged («понад 3170 ударних
  дронів, більше 1300 КАБів і 74 ракети»).
- **Why:** the only regular official **КАБ** figure (piterfm/Air Force above has no bombs), plus a
  second official drone/missile figure to set against the Air Force's daily counts summed by week.
- Weekly from mid-2024 (one March 2024 outlier), early posts often bombs only. **Gaps Apr–Sep 2025**
  where the tally went **month-to-date** («Лише від початку квітня …») — not parsed (a candidate
  second series).
- **Pipeline:** scripts/zelensky_weekly/ingest.py → zelensky-weekly.db → R2
  (update-zelensky-weekly-db.yml, Sat/Sun/Mon 20:00 Kyiv). The week is DERIVED from the post
  time (the post never dates it) — see the README.

### Stale / not machine-readable
- CSIS Russian Firepower Strike Tracker — STALE (only through 2024-11-30); just re-publishes piterfm.
- ISIS Shahed analysis — current but PDF only (cross-validation, not ingestion).
- Airwars Shahed Map — DEAD (through 2023-08-30).

---

## 3. Official Russian sources (Ukrainian losses + drones shot down over Russia) — GAP

The Russian MoD (Минобороны России) DOES post centrally — on mil.ru and its Telegram channel
("Минобороны России") — in two streams (confirmed 2026-05):
1. **Daily "Сводка" (SVO summary):** cumulative-since-2022 claims of destroyed Ukrainian materiel,
   including a running **UAV count** ("беспилотных летательных аппаратов"). Mirror of the GSUA losses
   report we ingest (RU LOSSES site).
2. **Air-defense intercept reports:** posted several times/day during attacks — "за минувшую ночь
   средствами ПВО перехвачено и уничтожено N украинских БПЛА," often with a **regional breakdown**
   (Moscow Obl., Bryansk, Kursk, …). RIA Novosti relays these into weekly tallies.

- **Still a GAP for ingestion — no digitized RU-MoD dataset found** (checked 2026-05). Every
  machine-readable "drones" dataset out there is UKRAINIAN-side (piterfm "Massive Missile Attacks" =
  what Russia *launched*, per UA Air Force — see §2), not a parse of the RU MoD's own claims.
- To use it we'd build our own scraper of mil.ru / the MoD Telegram, **same pattern as the GSUA
  scraper** — parse prose for (1) the daily cumulative UAV-destroyed number and (2) the air-defense
  intercept counts + regions.
- **Caveats:** claims are unverified (widely considered inflated); stream 2 counts drones
  **downed/intercepted**, a floor for drones *launched at Russia*, not the launch count itself.

### Status of what's IMPLEMENTED (scripts/ru_mod → ru-mod-ad.db, RU AIR DEFENSE - MoD site)
- We scrape stream 2 (air-defense intercepts) from @mod_russia via the t.me/s web preview (no API)
  with a telethon backfill option. Per-day totals + overnight/daytime split are charted.
- **Per-region counts:** the MoD format *changed over time*. In 2025 some night reports itemized
  per region ("42 – над территорией Саратовской области, 12 – над Ростовской, …", summing to the
  total); through 2026 they give only a total + a flat region list. The parser captures the itemized
  pairs into `ad_regions` when present, but all currently-scraped 2026 posts are total-only, so that
  table is empty until a telethon backfill into 2025. A per-region view should wait on that.
- **Window overlaps (possible double-count):** occasionally the MoD posts an evening update (e.g.
  "с 20.00 до 23.00 мск") *and* a separate overnight report that states no start time — we assume
  20:00, so the two windows overlap and the overnight count may re-include the evening's drones. We
  don't guess a different start; the build flags the later report in `ad_reports.notes` and warns.
  These sit on adjacent `report_date`s, so a single day's total isn't inflated; the open question is
  only whether the MoD itself re-counts across the two posts (unknowable from the text). The flag is
  recomputed from the latest version each run, so it never goes stale. As of the Jan–May 2026
  backfill: 3 such cases, all February.
- **Reported unit drift ("воздушные цели"):** the MoD occasionally reports a window's intercepts as
  **N воздушных целей** (air targets) rather than naming UAVs — first seen msg 66758, night of
  25 Aug 2026 ("перехвачены и уничтожены 148 воздушных целей"). That's a *superset* of БПЛА (may
  include cruise missiles / rockets). The parser handles the wording but tags the row
  `ad_reports.unit = 'air_target'` (default `'uav'`) so the two are never silently mixed; the day
  total still includes it, with `daily_ad.air_target_drones` isolating the part and a tooltip caveat
  on the chart. Until this was handled the post was dropped outright and 25 Aug read 39 instead of
  187 — an undercount that renders as a real value, which is why the ingest now also warns on a day
  that is missing one of its two reporting windows, not just on a day with no report at all.

### Ukrainian-LOSSES reporting by the MoD — degraded, REVISIT (noted 2026-05)
The MoD's cumulative Ukrainian-loss reporting has *thinned out over time*:
- **2025:** weekly "Сводка … о ходе проведения СВО **с DD month по DD month YYYY**" posts carried
  cumulative **equipment** losses (tanks, aircraft, UAVs, …) — but **no personnel** figures.
- **2026:** the cumulative-**loss** Сводки appear to be gone. Сводка posts still show up, but the ones
  our 2026 scrape captured are **operational/ceasefire narratives**, not loss tables — e.g. the
  8–11 May 2026 Victory-Day truce produced daily ("по состоянию на DD мая") and weekly ("со 2 по 8
  мая") Сводки reporting *truce-violation* counts, with no cumulative equipment/personnel totals.
  They're also **multi-part** (the same header repeats across [1/n] message parts).
- We now **store every Сводka-like post raw** in a `summaries` table (post_id, posted_at,
  `kind` ∈ {`svodka_weekly`, `svodka_daily`, `svodka`, `main_of_day`, `briefing`}, parsed
  header period, full text) **without parsing numbers**, so the source is retained whatever
  the format does next. The two new kinds (added 2026-06):
  - **`main_of_day`** — the channel's "📆 Главное за день … #ИтогиДня" daily-wrap-up
    posts. Recap the day's PVO totals in passing (e.g. "143 беспилотных летательных
    аппаратов") rather than reporting an intercept window. Detected via the
    `Главное за день` / `#ИтогиДня` markers in `SVODKA_GATE`.
  - **`briefing`** — "Тезисы брифинга …" briefing transcripts (e.g. msg 59941, the Dec
    2025 Putin-residence attack recap). Multi-region + time-windowed AD recaps that
    don't fit the single-window AD model. parse_report's `SVODKA_GATE` guard keeps them
    out of `ad_reports` while parse_summary stores them for a future structured parser.
- **`silent_days` table** (added 2026-06): dates verified to have no standalone MoD AD
  intercept post (e.g. ceasefire days when only a Сводka went out). Populated manually via
  `python ingest.py --mark-silent YYYY-MM-DD '<note>'` after auditing with
  `scripts/ru_mod/probe_gap.py` (add `--window night|day` when only one of the day's
  two windows was silent — a real pattern, e.g. 27 Jun and 17 Jul 2026 each got an
  overnight report and no daytime one). Used by the gap-day ingest warning to skip
  already-audited dates so a re-scan doesn't re-flag them. The frontend deliberately
  does NOT render these as 0-drone rows — a no-post day isn't a verified zero, so a
  chart gap is the honest signal.
- **REVISIT:** (a) telethon-backfill 2025 to recover the weekly equipment Сводки; (b) parse cumulative
  equipment from those; (c) pin down exactly when personnel reporting stopped (looks pre-2025 already);
  (d) compare equipment trend against the GSUA RU-LOSSES series. Deep history needs the telethon backend.

### NedSnow2019 (John Felix) Google Sheet — LIVE — ✅ INTEGRATED, DISPLAYED BEHIND A SWITCH (site "ua-losses-ru-mod-john-felix")
- **Integrated 2026-10-01.** No licence on the sheet; the maintainer was contacted and hasn't
  answered. CI backs the DB up to R2 twice a day; the site is built only with
  `SHOW_UA_LOSSES_RU_MOD=true` — `.env.development`, and in production the repo variable
  of that name, which `deploy.yml` passes to the build. See
  `scripts/ua_losses_ru_mod/README.md` for the sheet's structure and how it's stored. The
  analysis below predates it and still holds.
- https://docs.google.com/spreadsheets/d/1U1kZiRglakIO_rfyYaR2cNaD2DUNCGKWv60iDPspgFs/
  · maintainer https://x.com/NedSnow2019 · publicly readable, CSV-exportable
  (`?format=csv&gid=0`).
- Hand-maintained tracker compiled from the RU MoD Telegram channel + TASS reposts —
  effectively a digitization of what we'd otherwise scrape ourselves for the "stream 1"
  cumulative Ukrainian-losses claims described above. ~1,700 daily rows from 2022-02-24,
  ~285 columns with model-level granularity across tanks/IFVs/APCs (Leopard-2, Abrams,
  Challenger, Bradley, Marder, BMP-1/2, …), artillery (M777, Caesar, AHS Krab, …),
  MRLs (HIMARS, M270, BM-21, …), AA (Patriot, NASAMS, Iris-T, S-300, …), aircraft
  (Su-25/27, MiG-29, F-16, …), helicopters, UAVs (incl. LR OWA), plus a daily
  "servicemen killed/wounded" personnel column. Both cumulative and per-day delta
  columns are present per category.
- Complements our existing `ru-mod-ad` (which is stream 2 — air-defense intercepts of
  inbound RU MoD claims). Mirror of the GSUA RU-LOSSES series from the RU side.
- **Caveats before ingestion:**
  - Single hand-maintained sheet by an external person; no documented methodology, no
    edit history, sheet could be restructured or revoked at any time.
  - Column order is not stable across edits — parse by row-5 **header text**, not column
    index, and store long-format `(date, metric, value)` so the schema survives added/
    renamed columns. Build should abort on unrecognised headers (drift check) rather
    than silently dropping them.
  - Confirm license / attribution with the maintainer before publishing.
- **`UAVs (Daily)` vs `LR OWA UAVs (Daily)` — subset relationship, empirically:**
  Analysed against the 2026-06-30 snapshot of the sheet (1131 days where both fields
  are populated):
  - `UAVs (Daily)` ≥ `LR OWA UAVs (Daily)` on 98.3% of shared rows. The broader field
    is (almost always) a superset that contains the LR-OWA subset.
  - Pearson r = +0.911; typical ratio `UAV / LR_OWA` ≈ 2.7× (25/75th pct: 1.7×–6.1×),
    so LR OWA accounts for ~35–40% of the daily UAV number, with the rest being
    non-LR (tactical, ISR, FPV) UAV claims.
  - The 19 rows where `UAV < LR OWA` (plus 4 exact ties) are spread across 2023–2026
    (2:6:9:6 by year), so they're probably persistent RU-MoD reporting inconsistencies.
    Most Δs are single-digit; three outliers (−46, −47,
    −61) look like source-side errors in the daily bulletin, not sheet-transcription
    slips.
  - **Ingest implication:** don't sum `UAVs (Daily)` and `LR OWA UAVs (Daily)` — that
    double-counts by construction. Store both, expose them as related-but-distinct
    metrics in any downstream view, and pass through the ~2% negative-delta anomalies
    without correction (they're properties of the source, not our parser).
- **Pipeline shape if pursued:** daily CI snapshot of the CSV → header-driven long-format
  SQLite → R2, append-only/versioned-on-edit like our other ingest scripts. Treat as a
  **bootstrap** for stream 1 — the long-term authoritative path is still our own scraper
  of mil.ru / @mod_russia (per the REVISIT above).

---

## 4. Ukrainian strikes INTO Russia (drones launched at Russian territory)

### unmannedsystemstracker.com — reference only (NOT for ingestion)
- https://unmannedsystemstracker.com/ — updated through April 2026.
- Tracks USV strikes (vs Black Sea Fleet), UGV ops, UAV strikes (claims 822k+ w/ casualty figures),
  plus air-defence interceptions, Oryx equipment losses, territorial advances, and deep-strike logs
  (UA→RU refineries/air defense + RU→UA). In-browser CSV export per table; no stable API.
- Verdict (checked 2026-05): an AGGREGATOR, not a primary source. Inputs are sources we already
  catalogue — piterfm/PetroIvaniuk air defense, Oryx (via leedrake5), Mediazona/BBC named-KIA, ISW/CSIS.
  Updates ~quarterly (not daily), CSV is generated client-side (fragile to scrape), no stated license.
  Poor fit for our daily CI→R2→SQLite snapshot pattern. Keep as a human cross-check only; if we ever add
  a drone/naval-strike view, ingest the UPSTREAM repos (piterfm for air defense, leedrake5/Oryx for
  losses) rather than scraping this site. The only genuinely distinct content here is the USV/UGV/
  deep-strike logs, which have no machine-readable upstream + only quarterly freshness.

### Baker Institute — Ukraine strikes on Russian energy infrastructure — periodic
- bakerinstitute.org — ~272 strike events, Apr 2022–Feb 2026. Likely Excel/CSV on request.
  WebFetch blocked (403). Not confirmed live past Feb 2026.

---

## 5. OSINT / independent of either government

### leedrake5/Russia-Ukraine — LIVE — best OSINT equipment source
- https://github.com/leedrake5/Russia-Ukraine · MIT · pushed daily
- Oryx visually-confirmed equipment losses, machine-readable CSV mirror
  (`data/bySystem`, `byType`, FIRMS, Naalsio). Easy parse. Good counterweight to govt claims.

### lostarmour.info — LIVE (content) but NOT machine-readable (checked 2026-06-24)
- https://lostarmour.info/ — visually-confirmed equipment losses across the conflict
  (armour `/armour`, vehicles `/auto`, aviation `/avia`, air defense `/pvo`, artillery
  `/artd`/`/artc`, MRAPs `/mraps`, captured `/spoils`, plus geographic sections
  `/east`, `/kursk` etc.). Distinct from Oryx: more RU-side-leaning, finer per-incident
  geo-located photo/video catalogue rather than per-system aggregate counts.
- **No public API or data exports.** Site is PHP 5.4.16 behind DDoS-Guard. Probed
  `/api`, `/about` (both 404); `robots.txt` blocks parameterized + PHP URLs; sitemap
  lists only HTML page routes (`/stats/<system>`, `/news/<id>` × 1000+) — no JSON/CSV
  endpoints anywhere. The DDoS-Guard layer sets multiple `__ddgN_` cookies on every
  request, so bulk scraping needs cookie-aware sessions and likely trips rate limits
  on a bot UA. Contact: `admin@lostarmour.info`.
- **Verdict:** reference / cross-check only. Their schema is per-incident-with-image
  (different shape from our aggregate-counts model) and there's no machine path. If
  ever wanted as an ingestion source, email the admins first; a hand-rolled HTML
  scraper would be substantially more invasive than what we built for MoD or Petro.

### CIT «Сводки по обстрелам» — LIVE — ✅ INTEGRATED (DB + CI; not yet a site)
- https://t.me/CIT_shellings — Conflict Intelligence Team's shelling monitor.
- **Civilian** casualties (killed / injured) on BOTH sides, by region, compiled daily from
  official statements (OVA/police/prosecutors on the UA side, governors and occupation
  "officials" on the RU side). Occupied and government-held parts of an oblast are reported
  and stored **separately**. Covers Russian regions too (Belgorod, Kursk, Bryansk, Krasnodar…).
- **Source shape:** one post per day, window 20:00–20:00 **MSK** — so `report_date` is the window's
  END date (20 of its 24 hours). **Weekends are one 48-hour post** (`window_days = 2`, ~15% of
  summaries but ~26% of days). Long posts overrun Telegram's 4096-char limit and continue in the
  next message, so a report is **stitched** (`reports.part_ids`).
- **Pipeline:** scripts/cit_civilians/ingest.py → cit-civilians.db, via the public `t.me/s` web
  preview (no Telegram API account, stdlib only). Format starts **2023-10-16**; the channel itself
  starts 2023-09-02 with no summaries. `--backfill` walks the lot (~10,800 posts).
- **Self-validating.** Every post closes with its own total ("…как минимум о 26 погибших и 165
  пострадавших"), so each parse is checked against the source: `reports.reconciled`. Chart
  `reports.stated_*` — CIT's own headline, which parses on **100%** of posts from 2024 onward
  (the 64 posts of the 2023 era carry no total line at all). Measured over the full backfill —
  885 posts, 1,061 covered days, 2023-10-18 → 2026-09-10 — the per-region rows match the stated
  **killed** exactly on **82%** of posts and land within 3 on **injured** for **89%**, but match
  BOTH exactly on only **50%**; aggregate drift across the archive is **+0.9%** killed and
  **−1.0%** injured. So the breakdown is good to about a percent in aggregate while rarely exact
  on a given day — injured is the soft column.
- **Corrections are first-class.** Posts amend earlier days ("ещё одном пострадавшем … за 7
  сентября"), retract ("из подсчёта были исключены…"), and occasionally restate outright
  ("составляет 87 человек, а не 90"). Stored as signed rows keyed to the date they belong to, so
  `daily_revised` is a GROUP BY rather than a rewrite — nothing is ever overwritten. Empirically
  CIT's own daily total counts amendments but NOT retractions, which is why only the former are
  in the checksum.
- **Storage:** APPEND-ON-CHANGE / versioned-on-edit, keyed (post_id, scraped_at), `*_latest` views.
  Raw post text is kept, so the weaker 2023–2024 eras can be improved later with `--reparse`
  instead of a re-scrape.
- **Frontend:** none yet — DB and CI only.

### UALosses — LIVE — ✅ INTEGRATED (combined charts; CI wired, awaiting first R2 upload)
- https://ualosses.org/ + Kaggle `ol4ubert/confirmed-ukrainian-military-personnel-losses`
- Named, confirmed Ukrainian personnel losses from obituaries/OSINT, validated vs Mediazona/BBC.
  ~208k confirmed by mid-2026 (was ~91.5k Apr 2026). Broken out by **status** — dead / missing /
  prisoner / released-POW — not just KIA.
- **NOT a "weekly CSV."** It's a ~30 MB **xlsx workbook**; the 30 MB is almost all the 212k-row
  per-person `Database` sheet. We ingest only the pre-aggregated **daily** sheets — `ByDay` (col 1
  = the day's total) + `ByDayStatus` (the dead/missing/prisoner/released split) — into a tiny
  (~170 KB) `daily_losses` table. Parsed **positionally**, because column NAMES churn across
  versions (`NumberDay`→`NumberHelp`→`Number`; `ByDayStatus`, its `Released` column, and the
  per-person `Status` field each appeared at *different* versions) while positions stay put. Before
  ~v12 the project tracked deaths only (no status) → we fall back to `dead = number`.
- **Pipeline:** scripts/ua_losses/ingest.py → ua-losses.db. Dates are `DateEvent` (loss day), not
  publish day; pre-war tail dropped (`--since 2022-02-24`).
- **Storage:** APPEND-ONLY / versioned-on-edit (like ru_losses/mediazona), `daily_losses` keyed
  (date, scraped_at). ualosses continually revises past days — new IDs appended AND existing people
  **reclassified** (missing→dead/POW) — but the source keeps only the *current* status. Replaying
  the **Kaggle version history** (19 versions, ~Apr 2024–Jul 2026, ~bimonthly) oldest→newest via
  `--version N` + `backfill.sh` reconstructs that reclassification history retroactively; each
  version is stamped with its own data vintage as `scraped_at` so snapshots land chronologically.
  Floor + no-shrink guards.
- **Frontend:** wired into the homepage **combined charts** (MetricSource `ua-losses`, daily +
  monthly) — metrics Confirmed Dead / Missing / POW (Captured) / POW (Released). The raw daily
  total is stored but deliberately NOT charted (lumps killed/missing/captured/released into one
  misleading "losses" line; recoverable by stacking the split).
- **Data access:** Kaggle-only, HTTP Basic auth via KAGGLE_USERNAME / KAGGLE_KEY (`.env.kaggle`,
  gitignored) — same mechanism as piterfm §2. `--xlsx <path>` ingests a local workbook without creds.
- **Person-level breakout (future / not built):** the 212k-row `Database` sheet carries per-person
  identity + status + rank/unit/oblast/nationality (plus a `namefile` slug + link). Matching persons
  across versions proves *individual* transitions (v14→v19: 6,439 missing→dead, 1,826 missing→POW,
  764 POW→released, plus small correction reversals). A wartears-style **versioned `persons` table**
  (keyed by identity, ~200k rows, append-on-`updated`) would enable per-person transition tracking
  AND demographic breakdowns (by rank / branch / oblast / nationality / age) as new views —
  everything the daily aggregate can't express. Much larger ingest (~200k-row streamed parse per
  version, schema-adaptive across the version drift noted above); deferred.
- **Cross-check "missing" vs the live MVS registry (research idea / heavy caveats):** ualosses
  deep-links each missing person to Ukraine's MVS «безвісти» (missing-without-trace) registry at
  `wanted.mvs.gov.ua/searchbezvesti` via a pre-filled search (`PRUFM`/`PRUIM`/`PRUOT` = surname /
  name / patronymic, plus `BIRTH_DATE1` + `LOST_DATE1`). That registry is the authoritative
  government "still actively searched" list, so a person who has **dropped off it** has likely been
  resolved (found alive or identified dead). Cross-referencing our `missing` cohort against it could
  (a) flag ualosses `missing` records that are already stale, and (b) give an independent, faster
  signal on the missing→resolved transition than ualosses' ~bimonthly refresh. **Why it's an idea,
  not a near-term ingest:** the registry is search-only (no per-record permalink — the deep link
  lands on a filtered list, not a card), sits behind a WAF (403s automated fetches), matches only on
  fuzzy П.І.Б.+DOB (transliteration / DOB corrections break joins), and is a government site holding
  sensitive personal data — scraping it is invasive and legally/ethically weighty (cf. lostarmour
  §5). Absence from the registry isn't a clean signal either (records can be removed for reasons
  other than resolution). Treat as a **manual cross-check** at most until access terms are clear.
- **CI:** `.github/workflows/update-ua-losses-db.yml` — twice a month (07:00 UTC, 1st & 15th; the
  source re-uploads only ~every 2 months), `ingest.py --latest` pulls
  the current Kaggle version (KAGGLE_USERNAME/KAGGLE_KEY secrets), downloads the current DB from R2,
  appends, re-uploads. The job pip-installs openpyxl (the only non-stdlib ingest). `.env.production`
  carries `VITE_UA_LOSSES_DB_URL` → `…r2.dev/ua-losses.db`. **Pending:** the workflow hasn't run yet,
  so the R2 object doesn't exist — until the first run, selecting a UA-losses metric in production
  404s (it's not in the default charts, so nobody hits it unprompted). No dedicated site page
  (combined-charts only) — that's the remaining optional work.

### zhukovyuri/VIINA — LIVE
- https://github.com/zhukovyuri/VIINA · ODbL · pushed daily
- Geocoded violent-incident events from both sides' news, ML-classified. CSV. Medium parse.
  Good for event/geo data incl. strikes inside Russia.

### ACLED — LIVE but license-restricted
- acleddata.com / HDX `ukraine-acled-conflict-data`. API + CSV, weekly. Free tier aggregated only;
  disaggregated/real-time needs paid tier. Medium parse.

### Index (not a primary source)
- simonhuwiler/russo-ukrainian-data-ressources — useful link index, no license.

### Stale / avoid
- alexdrk14/RussoUkrainianWar_Dataset (last push 2024-07)
- CulleyHarrelson/RussiaUkraineWarEquipmentLosses (last push 2024-09)

---

## 6. Front-line weather (precipitation / temperature mapped to directions)

Idea: weather affects combat ops (precipitation, low temp, mud). No existing dataset maps weather
to the war's directions — but we can build it by mapping each GSUA direction to coordinates and
pulling a historical weather archive.

### Open-Meteo historical archive — LIVE — RECOMMENDED
- Archive (ERA5 reanalysis): `https://archive-api.open-meteo.com/v1/archive`
  - e.g. `?latitude=48.28&longitude=37.18&start_date=2026-05-18&end_date=2026-05-20&daily=temperature_2m_mean,precipitation_sum,rain_sum,snowfall_sum,wind_speed_10m_max&timezone=Europe/Kyiv`
- Returns daily (or hourly) temperature, precipitation, rain, snowfall, wind, etc. with units.
- Free, **no API key**, **CORS open** (`access-control-allow-origin: *`) → direct browser fetch
  works, same as russian-casualties.in.ua. Free tier is non-commercial, <10k calls/day (tiny for us).
- Parse: trivial — arrays aligned on a `time` (date) array; align on `date` with GSUA daily rows.

Approach:
- Static **direction → representative lat/lon** lookup (~15-20 rows, namesake town: Pokrovsk
  48.28/37.18, Kupyansk, Lyman, Kursk, etc.), curated once. Overlay precip/temp vs attack counts.
- Snapshot in the existing GitHub Action (1 call per direction per day) for resilience + to avoid
  hammering the free tier; direct browser fetch is the fallback.

Tradeoffs:
- A direction is a front line, not a point — single-town point is a fine approximation for
  temp/precip (regionally coherent ~50 km); averaging 2-3 points possible but likely overkill.
- Archive (ERA5) lags ~5 days. Recent days need the forecast endpoint
  (`api.open-meteo.com/v1/forecast?...&past_days=N`) to fill the gap.

---

## 7. Russian recruitment & budget-derived casualties (Janis Kluge / Russianomics) — GAP

### janiskluge.substack.com ("Russianomics") — LIVE (content) but NOT machine-readable
- https://janiskluge.substack.com/ — Janis Kluge (SWP). Tracks Russian **recruitment**
  (~800–1,000 contracts/day in early 2026, falling) and **personnel losses** (~250–300
  KIA/day), plus defense spending. Distinctive because it's derived from *Russian* budget
  data, not Ukrainian claims or OSINT obituaries — an independent third estimate.
- **Methodology (his, originally from iStories):** Russian regional + federal budget
  *execution* reports give (a) total signing-bonus outlays → ÷ per-recruit bonus =
  recruit count; (b) family death-compensation payouts → KIA count. Sample = ~40 regions
  (~47% of population), scaled to a national figure.
- **The catch — only charts, and they're flat PNGs.** Every figure is published as a
  static `substackcdn.com/image/fetch/...` PNG (verified 2026-05); there is **no backing
  dataset, CSV, or chart embed** (not Datawrapper/Flourish/Highcharts) to read. His
  separate budget browser (http://budget.jakluge.de, federal budget 2018–2025) is a JS
  viz with **no export/API** either, and covers federal totals — not the regional
  recruitment/casualty derivation.

### Is chart-scraping feasible? — technically yes, practically poor fit
- **Direct extraction = plot digitization** (WebPlotDigitizer-style pixel analysis, or OCR
  of the axis-labelled bars). Doable for a one-off, but **fragile and approximate**: it
  breaks every time he restyles a chart, can't be trusted to ±, and yields a handful of
  quarterly points — not a clean time series. A bad fit for our daily CI→R2→SQLite pattern,
  and the data only updates **quarterly** anyway. Not recommended as an ingestion source.
- **The right path is the upstream, not the charts.** His inputs are *public Russian
  Finance Ministry data* — federal budget execution + **regional budget execution reports**
  (roiv finance portals / budget.gov.ru / "Электронный бюджет"). Reconstructing his numbers
  means our own **research-grade scraper** of regional budget execution lines (signing
  bonuses, death compensation) + re-implementing the bonus-division methodology. That's a
  heavy, Russian-language, multi-source build (each region publishes differently) — far more
  than a CSV pull, in the same "build our own" tier as the RU-MoD scraper (§3).
- **Verdict:** keep as a **human cross-check / reference** for now (cite his posts when
  presenting GSUA/MoD personnel figures — his budget-derived KIA is a useful independent
  comparison). Treat full ingestion as a long-term GAP: it needs an upstream Russian-budget
  scraper, not chart-scraping, and its quarterly cadence suits a periodic view, not the
  daily dashboard. If pursued, ask Kluge directly — researchers often share the underlying
  spreadsheet on request, which would moot the whole extraction problem.

---

## 8. Territorial control — frontline / area held (mappers)

The question "who publishes *structured* data?" splits these sharply: two ship
machine-readable GeoJSON; the rest are images or charts only. Note this is **GIS
data (polygons), not the scalar daily-counts shape** the rest of the dashboard is
built on — a "territory lost/gained" view means computing polygon **area** per
snapshot (shapely/turf) and diffing consecutive days, plus handling large files.
Feasible as a **periodic (weekly/monthly) snapshot**, not a trivial CSV pull.

### DeepState (deepstatemap.live) — LIVE — ✅ STRUCTURED (best option)
- Ukrainian OSINT map, blended from UA MoD data + confirmed OSINT. ~2–3 day lag.
- **Public GeoJSON API** (verified 2026-05): `https://deepstatemap.live/api/history/last`
  returns the full FeatureCollection of occupied/frontline polygons; historical snapshots
  via `https://deepstatemap.live/api/history/<unix_ts>/geojson`. (The `/api/history` index
  itself returns `Unauthorized`, but `last` + per-timestamp `geojson` are open.)
- **Daily mirror:** `github.com/cyterat/deepstate-map-data` — Multipolygon GeoJSON of
  occupied territory, GPL-3.0, **updated daily 03:00 UTC** (pushed 2026-05-26). Cleaner to
  consume than the API for a daily CI snapshot.
- **Area methodology reference:** `github.com/conflict-investigations/deepstatemap-territory`
  — scrapes DeepState and computes total "occupied" km². STALE (last push 2023, no license),
  but the notebook shows exactly how to turn the polygons into a km² time series.
- To produce "territory gained/lost/day": snapshot the GeoJSON, compute area (equal-area
  projection), diff vs. previous snapshot. Heavy-ish geometry + large daily files, but the
  pipeline shape (snapshot → derive → store) matches ours.

### Playfra (playframap.github.io) — LIVE — ✅ STRUCTURED
- Repo `playframap/playframap.github.io` (pushed 2026-05-26) ships **daily
  `data/grayzone<DDMMYY>.geojson`** frontline/grayzone polygons (~85 files, raw-fetchable
  via raw.githubusercontent / GitHub Pages). Second independent structured source / good
  cross-check against DeepState. License not stated on the repo — confirm before use.

### ISW / Critical Threats — reference only (NOT structured)
- criticalthreats.org Russian Offensive Campaign Assessment + an interactive **ArcGIS
  StoryMap** (storymaps.arcgis.com), updated daily, with monthly time-lapse. **No official
  GeoJSON/shapefile/CSV download.** The backing ArcGIS FeatureServer can sometimes be queried
  unofficially, but it's undocumented and ToS-grey. Treat as authoritative human analysis /
  cross-check, not an ingestion source.

### War Mapper / "Poulet Volant" (warmapper.org) — numbers, but NOT structured
- Weekly control updates + **monthly territorial-change charts in km²** (UA side collated by
  OwlOSINT). The figures are exactly what we'd want, but published as **charts + Telegram
  posts**, with no documented data file/API (site returns 403 to fetchers). Same situation
  as Janis Kluge (§7): real numbers, no machine-readable feed → cross-check, or ask directly.

### Rybar (rybar.ru) — NOT structured (+ bias caveat)
- Pro-Russian (anonymous, ~1.1M followers). Maps shared as **images on Telegram**; an online
  map at `map.rybar.ru` is **subscription-gated**. No free structured export. Russian-MoD-aligned
  framing — only useful as an adversary-narrative counterpoint, not a data source.

### AMK Mapping — NOT structured
- English pro-Ukrainian OSINT Telegram/X channel (~46k). Control maps + strike overlays as
  **images / an interactive map**, updated several times daily. No data export.

**Bottom line:** of the five you named, only **DeepState** publishes a real structured feed
(GeoJSON API + GPL daily GitHub mirror); **Playfra** is a strong second (daily GeoJSON in a
public repo). ISW, War Mapper, Rybar, and AMK are image/chart-only → reference & cross-check,
not ingestion. If we add a territory view, DeepState is the primary source and the work is
GIS area-diffing on a periodic (not daily-scalar) cadence.

---

## 9. Russian missile stockpiles & production (HUR/GUR)

### HUR/GUR missile-stockpile disclosures — PROTOTYPE (branch `ru-missiles-hur`, not merged)
- Hand-curated `scripts/missile_stockpile/reports.json`: irregular (~2×/yr) Ukrainian-intelligence
  estimates of Russian missile **stockpiles + monthly production**. 9 disclosures Nov 2022 – Jul 2026
  (HUR/GUR via RBC, NV, Defense Express, Euromaidan — each report keeps `source` + a `note`).
- Read **directly from JSON** in the frontend (no DB/R2 — prototype). Site key `ru-missiles-hur`.
  Views: per-type grid (bound-shaped dots, shared/fit y-axis) + stacked-by-type bars on a time axis.
- **Shape:** each measurement carries a `bound` (up_to / at_least / approx / range / planned); a
  figure that lumps several types is kept as a `combined` bucket, never silently split; `as_of`
  (date the figures describe) is distinct from `reported_at` (date disclosed). Absent ≠ zero.
- **Not productionized:** no ingest pipeline (hand-edited); `sources/` HTML dumps kept out of the repo.

### TODO — reconcile with §2 attacks (piterfm) for a "consumption vs inventory" view
> **Worked example (Zircon):** `scripts/missile_stockpile/zircon-reconciliation.md` walks the
> stockpile-vs-attacks cross-check for one type — the Jul-2026 GUR disclosure vs recorded piterfm
> launches — including the ceiling-vs-floor bound trap, the Jul-18 bundle (category flip +
> unsplittable attribution), and why the ~70-missile gap is underdetermined (soft bounds + AFU
> launch-underreporting). Read it before wiring the view.

Both track the **same rounds** (Kh-101, Kalibr, Iskander-M/K, Kinzhal, Oniks, Zircon, KN-23…), so
attacks-`launched` (consumption) could be charted against stockpile/production (inventory). Checked
against the live `ru-air-attacks-gsua.db` (2022-09 → 2026-05): of the 17 stockpile types, all but
**Kh-55, Oreshnik, RM-48U** appear by name, and **~97% of *missile* launches map** — but only ~6% of
*all* launches, because ~94% are **Shahed-type drones** (absent from the stockpile set). Steps to make
the two joinable:

1. **One shared canonical type set** — reuse `missile_types` from reports.json and map both sides onto
   it. **Missiles only**: drones/UAVs and guided bombs (GBU/Aerial Bomb) have no stockpile counterpart,
   so exclude them from the comparison.
2. **Normalize names** — attacks uses Cyrillic-transliterated `X-` vs stockpile `Kh-`; alias the
   variants (`X-31P`/`X-31PD` → Kh-31, `X-59MK2` → Kh-59). Add `Banderol` and generic
   `Ballistic Missile`/ICBM (likely Oreshnik) to the canonical set or an explicit "unattributed" bucket.
3. **Resolve the bundling mismatch (the hard part)** — inconsistent in BOTH directions:
   - `X-101/X-555` fused in attacks but split (Kh-101 / Kh-555) in stockpile;
   - `Kh-22/Kh-32` fused in stockpile but split (X-22 / X-32) in attacks;
   - `Kh-29/31/35/58/59` fused in stockpile but split in attacks;
   - many attacks rows are multi-type bundles ("X-101/X-555 and Kalibr and Iskander-K") with **one**
     launched count.
   → Compare at the coarsest shared grain (fused families) and treat attacks bundles as `combined`
   buckets (same modelling already in reports.json); never fabricate a per-type split of a bundle's count.
4. **Decide the S-300/400 mapping** — attacks files these as ballistic strikes (`C-300/C-400`);
   stockpile separates the strike count (`rm48u`) from the AD pool (`s300_s400_ad`). Pick one
   (likely attacks → `rm48u`, the strike use).
5. **Surface the per-model attacks detail** — `daily_by_model` already exists in the attacks DB but is
   unused by the app; the cross-reference is **frontend-only** (no pipeline change). Mind the bound
   mismatch when overlaying: stockpile values are bounded *estimates*, attacks launches are *counts*.

---

## Current integration status (2026-06-24)

Done (each is a live R2 SQLite + a site-picker entry):
- **SBS** — direct API, `sbs.db`
- **GSUA per-direction combat** — `ru-attacks-gsua.db` (range-fetched via sql.js-httpvfs)
- **RU losses (GSUA national totals)** — `ru-losses-gsua-petroivaniuk.db`; PetroIvaniuk
  primary + mod.gov.ua freshness supplement (§1)
- **RU MoD air-defense intercepts** — `ru-mod-ad.db` (§3)
- **RU missile/UAV attacks (piterfm)** — `ru-air-attacks-gsua.db` (§2)
- **SBU Alfa monthly recap** — `sbu-alfa.db`; found on SBU's Telegram channel (t.me/SBUkr,
  public `t.me/s` preview), stored under the post's or the ssu.gov.ua press release's URL
- **UA losses claimed by the RU MoD** — `ua-losses-ru-mod-john-felix.db` from John Felix's
  sheet (§3). No licence: backed up to R2 by CI; the site is built only with
  `SHOW_UA_LOSSES_RU_MOD=true` (in production, the repo variable `deploy.yml` passes on).
- **Rubikon monthly recap** — `rubikon.db`; Центр «Рубикон» (RU UAV unit) posts one
  fixed-shape recap of the previous month on the 3rd–4th to @icpbtrubicon, scraped from
  the public `t.me/s` preview (no API account). Self-reported claims, «Поражены»
  (*engaged*) with no destroyed/damaged split; sorties and EW-jammed drones are stored
  and charted apart from the engaged counts. Series starts 2026-01.
- **Rubikon published strikes** — same `rubikon.db`, `report_type='monthly_digest'`.
  **Ingested and stored, but NOT surfaced in the UI** (no site, no page, not in the
  homepage metric picker). The channel's «Итоги <месяца>» posts count the strike videos
  it PUBLISHED, not targets claimed — a genuinely different measure, confirmed on the
  months where both series exist (published ≈ 20–25% of claimed overall, but ~10% for
  dugouts vs ~95% for tanks). Runs 2025-07 → 2026-08 (13 months, no 2025-12: Rubikon
  skipped it in favour of an annual summary), with a per-category breakdown only for
  2025-09 → 2026-03, in two different category shapes, and three headline figures that
  are floors («превысило N»).
  **These are Lostarmour's numbers.** Lostarmour catalogues and classifies Rubikon's
  published strike videos (every Rubikon post footer links «Статистика «Рубикона» на
  Lostarmour»), which is why the category set is coarser and unlike the recap's. So the
  right way to get this measure is Lostarmour's own data (§5) — API or DB if we can get
  access — not by transcribing Rubikon's monthly prose summary of it. The parser and
  rows stay so the history isn't lost if that route opens up; re-adding a view is a
  small change (the row types and the `queryEpisodes` read path are still in the
  frontend, just unused).
  *Checked 2026-09-07 — don't redo this scan:*
  - **Lostarmour's Telegram is [@lost_armour](https://t.me/lost_armour)** (Rubikon post
    2551 links `t.me/lost_armour/11100`). It **mirrors** Rubikon rather than publishing
    its own monthly stats: 6 of the 7 monthly «Итоги» posts Feb–Aug 2026 are byte-identical
    to Rubikon's, and the one that differs (June 2026, post 10145) is a *degraded* copy —
    mistitled «Итоги мая 2026», missing a line. **The per-category breakdown stops at
    March 2026 there too** (3 `Структура основных типов` posts across a 1 868-post
    Jan-2026→Sep-2026 window, same months as Rubikon's channel). No reason to switch source.
  - A **denser live series does exist** on both channels: «опубликовано свыше N 000
    эпизодов» milestone posts every ~5–7 days (46 000 by 2026-09-07), carrying a
    *cumulative percentage* structure with richer categories than the monthly digest —
    a nested UAV split (multirotor / fixed-wing / НРТК), infrastructure, VKS joint
    strikes, supply delivery, remote mining. **Not ingested:** per-interval counts would
    have to be differenced from `pct × cumulative N` at irregular milestones, where N is
    itself a floor («свыше 46 000») and pct is given to 0.1% — ±46 episodes per term
    against intervals of ~1 000, i.e. error comparable to signal. The posts' own deltas
    also use inconsistent baselines (one says «относительно отсечки в 40 000», the next
    45 000).
  - **lostarmour.info has no public machine path** (confirms §5): `robots.txt`,
    `sitemap.xml` and `/api` all 302; `/tags/rubicon` is plain server-rendered HTML with
    no embedded JSON, no pagination links, no per-item hrefs. Would need to email them.
  Not ingested from the same channel: the annual «Итоги 2025» roll-up (post 903), the
  cumulative "N 000 эпизодов" milestone posts, and the 2025 monthly sortie figures that
  Rubikon has published only as labels inside an infographic JPEG (post 2551).
- **Mediazona named deaths + probate estimate** — `mediazona.db`
- **RU missile stockpiles (HUR)** — prototype JSON, site `ru-missiles-hur` (§9)

Open work / candidate sources still on the board:
- **UALosses (Ukrainian personnel losses)** (§5) — ingest + combined-charts + CI workflow
  (`update-ua-losses-db.yml`) all wired; **pending only the workflow's first run** to create the R2
  object. Remaining optional: a dedicated site page. Backfilling the Kaggle version history
  reconstructs the status-reclassification history. Two follow-ons (see §5): breaking out the
  per-person `Database` sheet (individual transitions + demographic views), and a cross-check of
  `missing` records against the live MVS «безвісти» registry to spot already-resolved cases
  (search-only + WAF + fuzzy-match caveats — a research idea, not a clean ingest).
- **GSUA-Telegram-direct cumulative loss summaries** (§3 REVISIT) — same upstream channel
  the GSUA attacks scraper already targets, but the loss-summary posts are filtered out.
  Adding a second recogniser would give a parallel third source for §1, redundant with
  mod.gov.ua so deferred.
- **Telethon backfill of 2025 weekly Сводки** (§3 REVISIT) to recover the equipment
  trend before the format thinned in 2026.
- **Front-line weather via Open-Meteo** (§6) — direction → lat/lon overlay, not started.
- **Janis Kluge / Russianomics** (§7) — chart-scraping ruled out; would need a Russian
  regional-budget scraper if pursued.
- **DeepState territory polygons** (§8) — GeoJSON area-diffing on a periodic cadence
  if/when we add a territorial-control view.
- **lostarmour.info** (§5) — visually-confirmed losses, no machine path; reference only
  unless we email for access.
