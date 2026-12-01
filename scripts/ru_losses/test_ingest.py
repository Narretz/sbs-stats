"""
Unit tests for the RU losses parser (scripts/ru_losses/ingest.py).

Focus: the suspect-drop guard in parse_rows (catastrophic upstream typos
must not produce a -99% per-day delta) and the no-regression rule in
build's change detection (None in a fetch never overwrites a real stored
value).

Run with: pytest -v test_ingest.py   (from scripts/ru_losses/)
"""
import sqlite3
from pathlib import Path

import ingest as ig


# ── parse_rows: suspect-drop guard ────────────────────────────────────────────

def _equip_row(date: str, vehicles: int) -> dict:
    """Minimal Petro equipment record — only the columns parse_rows reads."""
    return {
        "date": date,
        "tank": 0, "APC": 0, "field artillery": 0, "MRL": 0,
        "anti-aircraft warfare": 0, "aircraft": 0, "helicopter": 0,
        "drone": 0, "vehicles and fuel tanks": vehicles, "naval ship": 0,
        "special equipment": 0, "cruise missiles": 0, "ground robotic systems": 0,
    }


def _personnel_row(date: str, personnel: int) -> dict:
    return {"date": date, "personnel": personnel, "POW": None}


class TestSuspectDropGuard:
    def test_typo_dropping_cum_by_90pct_yields_none(self):
        # Mirrors the real 2026-06-23 incident: Petro's vehicles cum went
        # 110827 → 11257 (a digit fell off). The previous version of parse_rows
        # would emit a -99570 per-day delta for loss-day 2026-06-23.
        equip = [
            _equip_row("2026-06-23", 110827),
            _equip_row("2026-06-24", 11257),  # typo: missing leading 1
            _equip_row("2026-06-25", 111720),  # Petro fixes the typo next day
        ]
        personnel = [
            _personnel_row("2026-06-23", 1_000_000),
            _personnel_row("2026-06-24", 1_001_000),
            _personnel_row("2026-06-25", 1_002_000),
        ]
        out = ig.parse_rows(equip, personnel)
        # report-day 2026-06-24 = loss-day 2026-06-23 → vehicles is the typo'd diff.
        assert out["2026-06-23"]["vehicles"] is None
        # The next day's delta is taken against the LAST GOOD cum (110827),
        # not the typo (11257) — so it's a sane positive number, not ~+100k.
        assert out["2026-06-24"]["vehicles"] == 111720 - 110827 == 893
        # Personnel (no typo) is unaffected on both days.
        assert out["2026-06-23"]["personnel"] == 1000
        assert out["2026-06-24"]["personnel"] == 1000

    def test_modest_negative_correction_passes_through(self):
        # A real GS correction is small relative to the running total — the
        # guard must not eat it. Drop of ~0.4% here (way under 50%).
        equip = [
            _equip_row("2026-05-01", 100_000),
            _equip_row("2026-05-02", 99_600),   # GS corrected down by 400
            _equip_row("2026-05-03", 100_200),
        ]
        personnel = [
            _personnel_row("2026-05-01", 500_000),
            _personnel_row("2026-05-02", 500_500),
            _personnel_row("2026-05-03", 501_000),
        ]
        out = ig.parse_rows(equip, personnel)
        assert out["2026-05-01"]["vehicles"] == -400  # real correction, kept
        assert out["2026-05-02"]["vehicles"] == 600

    def test_early_war_small_value_swing_not_suppressed(self):
        # MIN_PREV_FOR_GUARD keeps the guard from firing in early-war noise
        # where small absolute values can produce big relative swings.
        # vehicles=10 → 4 is a 60% drop but only 6 units; not a typo signature.
        equip = [
            _equip_row("2022-03-01", 10),
            _equip_row("2022-03-02", 4),
            _equip_row("2022-03-03", 12),
        ]
        personnel = [
            _personnel_row("2022-03-01", 5_000),
            _personnel_row("2022-03-02", 5_100),
            _personnel_row("2022-03-03", 5_200),
        ]
        out = ig.parse_rows(equip, personnel)
        assert out["2022-03-01"]["vehicles"] == -6  # passed through


# ── _is_meaningful_change: no-regression rule ─────────────────────────────────

class TestDuplicateDate:
    def test_repeated_date_keeps_first_record(self):
        # Mirrors 2026-11-13: Petro appended that day's totals labelled as a
        # second 2026-11-12 / day 1723. Overwriting with the second record
        # merged two days into loss-day 2026-11-11 (personnel 4740 for 2150).
        equip = [
            _equip_row("2026-11-11", 173526),
            _equip_row("2026-11-12", 173838),
            _equip_row("2026-11-12", 174307),
        ]
        personnel = [
            _personnel_row("2026-11-11", 1_614_180),
            _personnel_row("2026-11-12", 1_616_330),
            _personnel_row("2026-11-12", 1_618_920),
        ]
        out = ig.parse_rows(equip, personnel)
        assert out["2026-11-11"]["personnel"] == 2150
        assert out["2026-11-11"]["vehicles"] == 312
        # The dropped record isn't re-keyed to a day of its own.
        assert "2026-11-12" not in out


def _dated(rec: dict, day: int) -> dict:
    return {**rec, "day": day}


def _pair(date: str, day: int, personnel: int, vehicles: int) -> tuple[dict, dict]:
    """One report day's equipment + personnel records, with Petro's counter."""
    return (_dated(_equip_row(date, vehicles), day),
            _dated(_personnel_row(date, personnel), day))


def _files(*pairs: tuple[dict, dict]) -> tuple[list[dict], list[dict]]:
    return [e for e, _ in pairs], [p for _, p in pairs]


class TestDropMismatched:
    def test_mislabelled_newest_record_is_not_ingested(self):
        # Mirrors 2026-11-23: Petro published the 2026-11-22 report (day 1733)
        # labelled 2026-11-23. Taken at its label, its increment landed on
        # loss-day 2026-11-22 a second time, and the supplement — starting
        # after Petro's latest date — never fetched the real 2026-11-23 report.
        equip, personnel = _files(_pair("2026-11-20", 1731, 1_633_130, 177_536),
                                  _pair("2026-11-21", 1732, 1_634_860, 177_819),
                                  _pair("2026-11-23", 1733, 1_637_170, 178_062))
        equip, personnel, dropped = ig.drop_mismatched(equip, personnel)
        assert [r["date"] for r in equip] == ["2026-11-20", "2026-11-21"]
        assert [r["date"] for r in personnel] == ["2026-11-20", "2026-11-21"]
        assert dropped == {"2026-11-22", "2026-11-23"}
        # Petro's latest is now 2026-11-21 (loss-day 2026-11-20), which is
        # where main() starts the supplement: it fetches 2026-11-21 onwards.
        assert max(r["date"] for r in equip) == "2026-11-21"
        out = ig.parse_rows(equip, personnel, dropped)
        assert out["2026-11-20"]["personnel"] == 1730
        assert "2026-11-21" not in out and "2026-11-22" not in out

    def test_one_file_mismatched_drops_the_date_from_both(self):
        # Kept in the other file, the date would read as covered and the
        # supplement would skip it.
        equip, personnel = _files(_pair("2026-11-21", 1732, 1_634_860, 177_819),
                                  _pair("2026-11-22", 1733, 1_637_170, 178_062))
        personnel[1] = _dated(personnel[1], 1734)
        equip, personnel, _ = ig.drop_mismatched(equip, personnel)
        assert [r["date"] for r in equip] == ["2026-11-21"]
        assert [r["date"] for r in personnel] == ["2026-11-21"]

    def test_consistent_and_counterless_records_are_kept(self):
        equip, personnel = _files(_pair("2026-11-21", 1732, 1, 1),
                                  _pair("2026-11-22", 1733, 2, 2))
        personnel.append(_personnel_row("2026-11-23", 3))  # no `day` at all
        e2, p2, dropped = ig.drop_mismatched(equip, personnel)
        assert (e2, p2, dropped) == (equip, personnel, set())

    def test_increment_across_a_dropped_record_is_unknown(self):
        # The mislabelled 2026-11-22 record is still there when the correct
        # 2026-11-23 one arrives: 23 − 21 spans two days, so loss-day
        # 2026-11-22 is unknown rather than doubled. The day after diffs
        # against 2026-11-23 as usual.
        equip, personnel = _files(_pair("2026-11-20", 1731, 1_000, 100),
                                  _pair("2026-11-21", 1732, 2_000, 200),
                                  _pair("2026-11-22", 1735, 3_000, 300),  # wrong counter
                                  _pair("2026-11-23", 1734, 4_000, 400),
                                  _pair("2026-11-24", 1735, 5_000, 500),
                                  _pair("2026-11-25", 1736, 6_000, 600))
        out = ig.parse_rows(*ig.drop_mismatched(equip, personnel))
        assert out["2026-11-20"]["personnel"] == 1000
        assert out["2026-11-22"]["personnel"] is None
        assert out["2026-11-22"]["vehicles"] is None
        assert out["2026-11-23"]["personnel"] == 1000
        # 2026-11-25 is the day the dropped record's counter named, but nothing
        # was dropped between 24 and 25: a normal diff.
        assert out["2026-11-24"]["personnel"] == 1000

    def test_real_gap_is_diffed_as_usual(self):
        # No report for 2026-11-22, date and counter both skip it (a ceasefire,
        # say): the next report's increment is the GS's own figure since the
        # one before, so it stands.
        equip, personnel = _files(_pair("2026-11-21", 1732, 2_000, 200),
                                  _pair("2026-11-23", 1734, 4_000, 400))
        e2, p2, dropped = ig.drop_mismatched(equip, personnel)
        assert dropped == set()
        out = ig.parse_rows(e2, p2, dropped)
        assert out["2026-11-22"]["personnel"] == 2000


class TestBuildWithDroppedRecord:
    @staticmethod
    def _series(n: int = 400) -> list[tuple[dict, dict]]:
        """n consistent report days ending 2026-11-21, +1000 personnel a day."""
        from datetime import date, timedelta
        end = date(2026, 11, 21)
        pairs = []
        for i in range(n):
            d = end - timedelta(days=n - 1 - i)
            day = (d - ig.WAR_DAY_ZERO).days
            pairs.append(_pair(d.isoformat(), day, 1_000 * i, 100 * i))
        return pairs

    @staticmethod
    def _latest(db: Path, loss_day: str) -> int:
        conn = sqlite3.connect(db)
        try:
            return conn.execute(
                "SELECT personnel FROM daily_losses WHERE date = ? "
                "ORDER BY scraped_at DESC LIMIT 1", (loss_day,)).fetchone()[0]
        finally:
            conn.close()

    def test_dropped_day_keeps_its_stored_row_and_does_not_abort(
        self, tmp_path: Path, monkeypatch,
    ):
        db = tmp_path / "ru-losses.db"
        supplement = {
            "2026-11-21": {"reported_at": "2026-11-22", "personnel": 2310},
            "2026-11-22": {"reported_at": "2026-11-23", "personnel": 2471},
        }
        # Run 1: Petro through report-day 2026-11-21; mod.gov.ua fills the
        # loss days after it.
        ig.build(db, *_files(*self._series()), supplement=supplement)
        assert self._latest(db, "2026-11-22") == 2471

        # Run 2: Petro adds the 2026-11-22 report mislabelled 2026-11-23, and
        # mod.gov.ua is unreachable. Two stored loss days are then missing
        # from the fetch; that is the dropped record, not a broken fetch, so
        # the shrinking-dataset guard must not abort, and nothing changes.
        monkeypatch.setattr(ig, "datetime", _LaterDatetime)
        pairs = self._series() + [_pair("2026-11-23", 1733, 999_999, 99_999)]
        equip, personnel, dropped = ig.drop_mismatched(*_files(*pairs))
        inserted, _, _ = ig.build(db, equip, personnel, supplement=None,
                                  dropped=dropped)
        assert inserted == 0
        assert self._latest(db, "2026-11-21") == 2310
        assert self._latest(db, "2026-11-22") == 2471


    def test_supplemented_tail_survives_an_unreachable_mod_gov_ua(
        self, tmp_path: Path, monkeypatch,
    ):
        # 2026-12-01: run 1 stored loss day 2026-11-22 from mod.gov.ua, ahead
        # of Petro. Run 2: Petro hasn't moved and mod.gov.ua answers 403, so
        # the supplement is empty. The fetch is one day short of the DB, but
        # only by the supplement's own day — not a shrinking dataset.
        db = tmp_path / "ru-losses.db"
        ig.build(db, *_files(*self._series()), supplement={
            "2026-11-21": {"reported_at": "2026-11-22", "personnel": 2310},
        })
        monkeypatch.setattr(ig, "datetime", _LaterDatetime)
        inserted, distinct, _ = ig.build(db, *_files(*self._series()),
                                         supplement={})
        assert inserted == 0
        assert distinct == 401
        assert self._latest(db, "2026-11-21") == 2310

    def test_truncated_petro_fetch_still_aborts(self, tmp_path: Path):
        import pytest
        db = tmp_path / "ru-losses.db"
        ig.build(db, *_files(*self._series()))
        short = self._series()[:-(ig.MAX_SUPPLEMENT_TAIL + 1)]
        with pytest.raises(RuntimeError, match="shrinking"):
            ig.build(db, *_files(*short), supplement={})


class _LaterDatetime(ig.datetime):
    """A second run's clock, so its scraped_at can't collide with the first."""
    @classmethod
    def now(cls, tz=None):
        return ig.datetime(2030, 1, 1, tzinfo=tz)


class TestNoRegression:
    def test_none_fetched_keeps_stored_real_value(self):
        # The suspect-drop guard turns the typo'd day's metric into None.
        # Without this rule, that None would overwrite a previously-stored
        # real value (e.g. yesterday's correct MoD-supplement delta of 430),
        # losing real data. With the rule, the None is treated as "no info."
        stored = (1260, 6, 4, 60, 2, 3, 0, 0, 1873, 430, 0, 4, 0, 7, None)
        fetched = [1260, 6, 4, 60, 2, 3, 0, 0, 1873, None, 0, 4, 0, 7, None]
        assert ig._is_meaningful_change(stored, fetched) is False

    def test_real_change_still_inserts(self):
        # A genuine correction must still go through.
        stored = (1260, 6, 4, 60, 2, 3, 0, 0, 1873, 430, 0, 4, 0, 7, None)
        fetched = [1260, 6, 4, 60, 2, 3, 0, 0, 1873, 425, 0, 4, 0, 7, None]
        assert ig._is_meaningful_change(stored, fetched) is True

    def test_new_date_inserts(self):
        # Stored=None → unconditionally insert (new loss-day).
        fetched = [1260, 6, 4, 60, 2, 3, 0, 0, 1873, 430, 0, 4, 0, 7, None]
        assert ig._is_meaningful_change(None, fetched) is True

    def test_first_real_value_for_a_metric_inserts(self):
        # Going from None → real value DOES insert (we gained information).
        stored = (1260, 6, 4, 60, 2, 3, 0, 0, 1873, None, 0, 4, 0, 7, None)
        fetched = [1260, 6, 4, 60, 2, 3, 0, 0, 1873, 430, 0, 4, 0, 7, None]
        assert ig._is_meaningful_change(stored, fetched) is True

    def test_exact_match_no_insert(self):
        stored = (1260, 6, 4, 60, 2, 3, 0, 0, 1873, 430, 0, 4, 0, 7, None)
        fetched = list(stored)
        assert ig._is_meaningful_change(stored, fetched) is False


# ── end-to-end: rerun against a DB that already has the manual correction ────

class TestBuildPreservesManualFix:
    def test_typo_fetch_does_not_clobber_stored_fix(self, tmp_path: Path):
        # Real incident: at the time of the second CI run, the DB already
        # had a manual correction (vehicles=430) as the latest version for
        # 2026-06-23. The typo'd fetch produced -99570 again; pre-fix, that
        # appended a new bad version that won the latest-snapshot read.
        # Post-fix: suspect-drop guard turns -99570 into None, no-regression
        # rule keeps the stored 430.
        equip = [
            _equip_row("2026-06-23", 110_827),
            _equip_row("2026-06-24", 11_257),  # typo
        ]
        # Pad with enough prior days to clear MIN_ROWS_FLOOR (365). They all
        # share the same vehicles cum so the per-day delta is 0 and parse_rows
        # is happy.
        from datetime import date, timedelta
        base = date(2025, 1, 1)
        for offset in range(400):
            d = (base + timedelta(days=offset)).isoformat()
            equip.append(_equip_row(d, 100_000))
        personnel = [_personnel_row(r["date"], 500_000) for r in equip]

        db = tmp_path / "ru-losses.db"
        # Seed: manual correction (vehicles=430) as the latest stored version
        # for loss-day 2026-06-23. Mirrors what's in prod after our patch.
        conn = sqlite3.connect(db)
        cols = ", ".join(f"{m} INTEGER" for m in ig.METRICS)
        conn.execute(
            f"CREATE TABLE daily_losses (date TEXT NOT NULL, scraped_at TEXT NOT NULL, "
            f"reported_at TEXT, {cols}, PRIMARY KEY (date, scraped_at))"
        )
        seed = {m: 0 for m in ig.METRICS}
        seed["vehicles"] = 430
        collist = ", ".join(["date", "scraped_at", "reported_at"] + ig.METRICS)
        placeholders = ", ".join(["?"] * (len(ig.METRICS) + 3))
        conn.execute(
            f"INSERT INTO daily_losses ({collist}) VALUES ({placeholders})",
            ["2026-06-23", "2026-06-25T10:28:30+00:00", "2026-06-24",
             *[seed[m] for m in ig.METRICS]],
        )
        conn.commit()
        conn.close()

        ig.build(db, equip, personnel, supplement=None)

        # The latest snapshot for 2026-06-23 must still be our 430 fix.
        conn = sqlite3.connect(db)
        row = conn.execute(
            "SELECT vehicles FROM daily_losses WHERE date='2026-06-23' "
            "ORDER BY scraped_at DESC LIMIT 1"
        ).fetchone()
        conn.close()
        assert row[0] == 430

    def test_other_metric_change_does_not_clobber_nulled_metric(
        self, tmp_path: Path,
    ):
        # Inserts are row-level: when *another* metric triggers a write,
        # the row-merge must keep the stored real value for the metric the
        # suspect-drop guard nulled — otherwise the correction is lost
        # when another metric on the same day legitimately changes.
        equip = [
            _equip_row("2026-06-23", 110_827),
            _equip_row("2026-06-24", 11_257),  # vehicles typo
        ]
        # personnel on the typo'd loss-day (2026-06-23) is fine and rises
        # by 1500 (vs stored 1000), so personnel triggers a write.
        personnel = [
            _personnel_row("2026-06-23", 1_000_000),
            _personnel_row("2026-06-24", 1_001_500),
        ]
        from datetime import date, timedelta
        base = date(2025, 1, 1)
        for offset in range(400):
            d = (base + timedelta(days=offset)).isoformat()
            equip.append(_equip_row(d, 100_000))
            personnel.append(_personnel_row(d, 500_000))

        db = tmp_path / "ru-losses.db"
        conn = sqlite3.connect(db)
        cols = ", ".join(f"{m} INTEGER" for m in ig.METRICS)
        conn.execute(
            f"CREATE TABLE daily_losses (date TEXT NOT NULL, scraped_at TEXT NOT NULL, "
            f"reported_at TEXT, {cols}, PRIMARY KEY (date, scraped_at))"
        )
        seed = {m: 0 for m in ig.METRICS}
        seed["vehicles"] = 430
        seed["personnel"] = 1000
        collist = ", ".join(["date", "scraped_at", "reported_at"] + ig.METRICS)
        placeholders = ", ".join(["?"] * (len(ig.METRICS) + 3))
        conn.execute(
            f"INSERT INTO daily_losses ({collist}) VALUES ({placeholders})",
            ["2026-06-23", "2026-06-25T10:28:30+00:00", "2026-06-24",
             *[seed[m] for m in ig.METRICS]],
        )
        conn.commit()
        conn.close()

        ig.build(db, equip, personnel, supplement=None)

        conn = sqlite3.connect(db)
        row = conn.execute(
            "SELECT vehicles, personnel FROM daily_losses WHERE date='2026-06-23' "
            "ORDER BY scraped_at DESC LIMIT 1"
        ).fetchone()
        conn.close()
        # vehicles kept from stored (430), personnel updated to new computed delta.
        assert row == (430, 1500)


# ── mod.gov.ua supplement: a fetch error degrades, never aborts ──────────────

class TestModSupplementFetchErrors:
    """mod.gov.ua answered 403 to the CI runner on 2026-11-13 and 2026-11-15
    and the HTTPError propagated out of fetch_supplement, failing the whole
    ingest — so the PetroIvaniuk update it had already fetched never shipped.
    """

    def _patch(self, monkeypatch, responses):
        import urllib.error
        from datetime import date as date_cls

        import mod_gov_ua

        def fake_fetch_day(url_date: date_cls):
            r = responses[url_date.isoformat()]
            if isinstance(r, BaseException):
                raise r
            return r

        monkeypatch.setattr(mod_gov_ua, "fetch_day", fake_fetch_day)
        return mod_gov_ua, urllib.error

    def test_403_returns_empty_supplement(self, monkeypatch):
        from datetime import date as date_cls
        import urllib.error
        mod, _ = self._patch(monkeypatch, {
            "2026-11-15": urllib.error.HTTPError(
                "https://mod.gov.ua/x", 403, "Forbidden", {}, None),
        })
        assert mod.fetch_supplement("2026-11-13", date_cls(2026, 11, 15)) == {}

    def test_error_after_a_good_day_keeps_that_day(self, monkeypatch):
        from datetime import date as date_cls
        mod, _ = self._patch(monkeypatch, {
            "2026-11-14": {"tanks": 3},
            "2026-11-15": TimeoutError("timed out"),
        })
        got = mod.fetch_supplement("2026-11-12", date_cls(2026, 11, 15))
        assert got == {"2026-11-13": {"reported_at": "2026-11-14", "tanks": 3}}

    def test_unparseable_page_still_raises(self, monkeypatch):
        # A page that fetched but yielded no bullets is a format change,
        # not an outage — that stays loud.
        from datetime import date as date_cls
        import pytest
        mod, _ = self._patch(monkeypatch, {
            "2026-11-15": RuntimeError("no recognised bullets"),
        })
        with pytest.raises(RuntimeError):
            mod.fetch_supplement("2026-11-13", date_cls(2026, 11, 15))
