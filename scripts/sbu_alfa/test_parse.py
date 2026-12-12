#!/usr/bin/env python3
"""
test_parse.py — golden-value tests against the known SBU Alpha articles.

Each fixture HTML in scripts/sbu_alfa/fixtures/ is parsed and compared against
the expected counter map. The expected values come from the source articles
themselves (verified against ssu.gov.ua for May, and mirrors for March/April).

Run: pytest scripts/sbu_alfa/test_parse.py -q
"""
from __future__ import annotations

from pathlib import Path

import pytest

from parse import extract_text, parse

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _parsed(name: str):
    path = FIXTURES / f"{name}.html"
    if not path.exists():
        # The *.html fixtures are tracked (see .gitignore), but one can still
        # be missing — added locally and not yet committed. Skip (visibly)
        # rather than erroring, so a real parser regression isn't buried under
        # missing-file failures.
        pytest.skip(f"fixture {path.name} is not in the repo")
    return parse(extract_text(path.read_text()))


def _by_cat(report) -> dict[str, tuple[int, str]]:
    return {c.category: (c.value, c.bound) for c in report.counters}


# Expected per the source articles. (value, bound)
MARCH_EXPECTED = {
    "enemy_casualties":         (10_200, "at_least"),
    "targets_total":     (7_346,  "exact"),
    "targets_destroyed": (5_122,  "exact"),
    "targets_damaged":   (2_224,  "exact"),
    "drones":            (2_218,  "exact"),
    "comms":             (1_279,  "exact"),
    "fortifications":    (1_606,  "exact"),
    "vehicles_light":    (810,    "exact"),
    "vehicles_moto":     (422,    "exact"),
    "vehicles_trucks":   (187,    "exact"),
    "artillery":         (90,     "exact"),
    "armored_total":     (59,     "exact"),
    "mlrs":              (10,     "exact"),
}
APRIL_EXPECTED = {
    "enemy_casualties":         (10_000, "at_least"),
    "targets_total":     (10_518, "exact"),
    "targets_destroyed": (7_649,  "exact"),
    "targets_damaged":   (2_869,  "exact"),
    "drones":            (4_204,  "exact"),
    "comms":             (1_427,  "exact"),
    "fortifications":    (1_556,  "exact"),
    "vehicles_light":    (1_138,  "exact"),
    "vehicles_moto":     (605,    "exact"),
    "vehicles_trucks":   (287,    "exact"),
    "artillery":         (97,     "exact"),
    "armored_total":     (69,     "exact"),
    "tanks":             (23,     "exact"),
    "ifvs":              (46,     "exact"),
    "air_defense":       (29,     "exact"),
    "radar":             (21,     "exact"),
    "mlrs":              (16,     "exact"),
    "aircraft":          (2,      "exact"),
}
MAY_EXPECTED = {
    "enemy_casualties":            (8_000, "at_least"),
    "drones":               (5_535, "exact"),
    "vehicles_auto_total":  (2_807, "exact"),
    "comms":                (2_214, "exact"),
    "fortifications":       (1_781, "exact"),
    "depots":               (123,   "exact"),
    "artillery":            (101,   "exact"),
    "armored_total":        (62,    "exact"),
    "tanks":                (15,    "exact"),
    "ifvs":                 (47,    "exact"),
    "air_defense":          (35,    "exact"),
    "radar":                (23,    "exact"),
    "watercraft":           (22,    "exact"),
    "mlrs":                 (11,    "exact"),
}
# June 2026 uses varied phrasings the earlier months didn't (nominative
# case after 2/3/4 numerals, alternate long-form air-defense wording,
# "одиниць авіаційної техніки" instead of "літак") — the regexes are
# widened to cover both. It also introduces the "розрахунки БпЛА" (UAV-crew)
# category (now tracked as drone_crews).
JUNE_EXPECTED = {
    "enemy_casualties":            (5_500, "at_least"),
    "drones":               (6_909, "exact"),
    "drone_crews":          (433,   "exact"),
    "vehicles_auto_total":  (2_402, "exact"),
    "comms":                (1_722, "exact"),
    "fortifications":       (1_395, "exact"),
    "depots":               (161,   "exact"),
    "artillery":            (78,    "exact"),
    "armored_total":        (33,    "exact"),
    "tanks":                (7,     "exact"),
    "ifvs":                 (26,    "exact"),
    "air_defense":          (14,    "exact"),
    "radar":                (34,    "exact"),
    "mlrs":                 (16,    "exact"),
    "aircraft":             (2,     "exact"),
    "watercraft":           (8,     "exact"),
}
# July 2026 exercises the three parser fixes: nominative "23 засоби ППО"
# (air_defense, was genitive-only), the "БК" abbreviation in "233 склади з БК"
# (depots), and "549 розрахунків БпЛА" (drone_crews).
JULY_EXPECTED = {
    "enemy_casualties":            (6_000, "approx"),
    "drones":               (8_748, "exact"),
    "drone_crews":          (549,   "exact"),
    "vehicles_auto_total":  (3_297, "exact"),
    "comms":                (2_182, "exact"),
    "fortifications":       (1_207, "exact"),
    "depots":               (233,   "exact"),
    "artillery":            (54,    "exact"),
    "armored_total":        (67,    "exact"),
    "tanks":                (20,    "exact"),
    "ifvs":                 (47,    "exact"),
    "air_defense":          (23,    "exact"),
    "radar":                (22,    "exact"),
    "mlrs":                 (18,    "exact"),
    "aircraft":             (13,    "exact"),
    "watercraft":           (26,    "exact"),
}

# August 2026 ("шостий місяць поспіль") drifts in two more case endings, both
# after a numeral ending in 1 / in 2–4: "2791 антену та вузол зв’язку"
# (nom./acc. SINGULAR "вузол", where every other form is "вузл-") and "33
# бойові броньовані машини" (nom. pl., where earlier months had the genitive
# "бойових броньованих машин"). Both lines were dropped before the widening.
AUGUST_EXPECTED = {
    "enemy_casualties":            (6_000, "approx"),
    "drones":               (9_142, "exact"),
    "drone_crews":          (756,   "exact"),
    "vehicles_auto_total":  (2_977, "exact"),
    "comms":                (2_791, "exact"),
    "fortifications":       (1_183, "exact"),
    "depots":               (222,   "exact"),
    "artillery":            (48,    "exact"),
    "armored_total":        (46,    "exact"),
    "tanks":                (13,    "exact"),
    "ifvs":                 (33,    "exact"),
    "air_defense":          (17,    "exact"),
    "radar":                (26,    "exact"),
    "mlrs":                 (23,    "exact"),
    "aircraft":             (4,     "exact"),
    "watercraft":           (20,    "exact"),
}

# The first recap given in thousands ("майже 11 тис. окупантів"), with two new
# categories and IFVs abbreviated ("1 танк та 8 ББМ").
OCTOBER_EXPECTED = {
    "enemy_casualties":            (11_000, "approx"),
    "drones":               (4_883, "exact"),
    "comms":                (2_388, "exact"),
    "vehicles_auto_total":  (2_251, "exact"),
    "fortifications":       (710,   "exact"),
    "drone_crews":          (508,   "exact"),
    "depots":               (106,   "exact"),
    "artillery":            (14,    "exact"),
    "mlrs":                 (13,    "exact"),
    "air_defense":          (12,    "exact"),
    "command_posts":        (11,    "exact"),
    "armored_total":        (9,     "exact"),
    "tanks":                (1,     "exact"),
    "ifvs":                 (8,     "exact"),
    "radar":                (9,     "exact"),
    "watercraft":           (5,     "exact"),
    "missile_systems":      (1,     "exact"),
}


_ALL = [
    ("march", MARCH_EXPECTED, "2026-03"),
    ("april", APRIL_EXPECTED, "2026-04"),
    ("may",   MAY_EXPECTED,   "2026-05"),
    ("june",  JUNE_EXPECTED,  "2026-06"),
    ("july",  JULY_EXPECTED,  "2026-07"),
    ("august", AUGUST_EXPECTED, "2026-08"),
    ("october", OCTOBER_EXPECTED, "2026-10"),
]


@pytest.mark.parametrize("name, expected, period", _ALL)
def test_parse_counters(name, expected, period):
    report = _parsed(name)
    assert report.period == period, f"{name}: period {report.period} != {period}"
    assert report.report_type == "monthly_top1"
    got = _by_cat(report)
    for cat, (val, bound) in expected.items():
        assert cat in got, f"{name}: missing category {cat} (got {sorted(got)})"
        assert got[cat] == (val, bound), f"{name}: {cat} = {got[cat]} != {(val, bound)}"


@pytest.mark.parametrize("name, expected, _period", _ALL)
def test_no_unexpected_categories(name, expected, _period):
    """If we silently start matching extra categories, surface that.

    Parametrized rather than looped so a fixture missing from the checkout
    skips only its own month instead of the whole check.
    """
    got = _by_cat(_parsed(name))
    extra = set(got) - set(expected)
    assert not extra, f"{name}: unexpected categories {extra}"


@pytest.mark.parametrize("name, expected, _period", _ALL)
def test_no_drift_on_known_fixtures(name, expected, _period):
    """Every counter line in the known articles is claimed by some category —
    so the drift detector stays silent. If SBU adds/renames a category, this is
    the safety net that turns a silent drop into a visible warning."""
    assert _parsed(name).unmatched == [], f"{name}: unexpected drift {_parsed(name).unmatched}"


def test_drift_detector_flags_a_missed_counter():
    """Remove drone_crews from the category table and confirm July's
    '549 розрахунків БпЛА' line surfaces as unmatched — while page chrome
    (dates, nav) outside the counter box does not."""
    import parse as _p
    saved = _p.CATEGORIES
    _p.CATEGORIES = [c for c in saved if c[0] != "drone_crews"]
    try:
        report = _parsed("july")
    finally:
        _p.CATEGORIES = saved
    assert any("розрахунк" in u for u in report.unmatched), report.unmatched
    # And nothing spurious from the surrounding page (only the one real miss).
    assert len(report.unmatched) == 1, report.unmatched


# The headline's qualifier and number, in the forms SBU has used and the ones
# it plausibly will — the bound is what the frontend prefixes ("≥", "~").
@pytest.mark.parametrize("text, value, bound", [
    ("понад 10 200 ворожих піхотинців", 10_200, "at_least"),
    ("понад 8 000 окупантів", 8_000, "at_least"),
    ("майже 6000 окупантів", 6_000, "approx"),
    ("майже 11 тис. окупантів", 11_000, "approx"),
    ("ліквідували 11 тисяч окупантів", 11_000, "exact"),
    ("близько 10,5 тис. окупантів", 10_500, "approx"),
    ("більше ніж 9000 окупантів", 9_000, "at_least"),
    ("більш як 7000 загарбників", 7_000, "at_least"),
    ("щонайменше 7 тис. російських окупантів", 7_000, "at_least"),
    ("не менше 6500 окупантів", 6_500, "at_least"),
    ("як мінімум 6500 окупантів", 6_500, "at_least"),
    ("орієнтовно 6500 одиниць особового складу", 6_500, "approx"),
    ("до 500 окупантів", 500, "up_to"),
])
def test_kia_qualifiers(text, value, bound):
    got = _by_cat(parse(text))
    assert got["enemy_casualties"] == (value, bound)


def test_qualifier_must_stand_before_the_number():
    """Only the word directly before a figure qualifies it — "до" ending a
    word, or a qualifier belonging to the previous line, doesn't."""
    got = _by_cat(parse("понад 10 000 окупантів. Також уражено: 5 одиниць водного транспорту"))
    assert got["watercraft"] == (5, "exact")
    assert got["enemy_casualties"] == (10_000, "at_least")


# The November 2026 recap, read from SBU's Telegram channel
# (https://t.me/SBUkr/19266; fixtures/telegram-19266.html is its preview page).
# It names the month only as "Листопад став…" and "за минулий місяць", and
# leads with a daily record ("майже 1200 окупантів") before the month's casualties,
# the first recap to split it into killed and wounded.
NOVEMBER_RECAP_ID = 19266
NOVEMBER_EXPECTED = {
    "enemy_casualties":            (18_533, "exact"),
    "enemy_killed":         (12_392, "exact"),
    "enemy_wounded":        (6_141,  "exact"),
    "drones":               (3_138, "exact"),
    "vehicles_auto_total":  (2_395, "exact"),
    "comms":                (1_485, "exact"),
    "fortifications":       (575,   "exact"),
    "drone_crews":          (456,   "exact"),
    "depots":               (80,    "exact"),
    "infrastructure":       (75,    "exact"),
    "armored_total":        (25,    "exact"),
    "tanks":                (1,     "exact"),
    "ifvs":                 (24,    "exact"),
    "radar":                (20,    "exact"),
    "air_defense":          (15,    "exact"),
    "mlrs":                 (12,    "exact"),
    "command_posts":        (12,    "exact"),
    "artillery":            (11,    "exact"),
    "watercraft":           (9,     "exact"),
    "missile_systems":      (2,     "exact"),
}


def test_november_post_is_dated_and_read_from_its_monthly_total():
    import telegram as tg

    from parse import is_monthly_recap

    html = (FIXTURES / "telegram-19266.html").read_text(encoding="utf-8")
    posts = tg.posts_on_page(html)[0]
    reports = {pid: parse(text, tg.kyiv_date(dt)) for pid, dt, text in posts}
    report = reports[NOVEMBER_RECAP_ID]
    assert report.period == "2026-11"
    assert report.report_type == "monthly_top1"
    assert _by_cat(report) == NOVEMBER_EXPECTED
    # The looser month fallbacks date some ordinary posts too; the counter
    # gate is what keeps them out.
    assert [pid for pid, r in reports.items() if is_monthly_recap(r)] == [NOVEMBER_RECAP_ID]


@pytest.mark.parametrize("text, published_at, period", [
    ("Загалом за минулий місяць воїни знешкодили", "2026-12-12", "2026-11"),
    # January's "last month" is the previous year's December, whatever year
    # the text mentions.
    ("за минулий місяць, 2026 рік", "2027-01-09", "2026-12"),
    # A named month wins over the relative phrase.
    ("За підсумками жовтня і за минулий місяць", "2026-12-12", "2026-10"),
    ("У жовтні, як і за минулий місяць", "2026-12-12", "2026-10"),
    # A bare nominative is dated by the posting, like a locative.
    ("Листопад став особливо результативним", "2026-12-12", "2026-11"),
    ("Грудень став особливо результативним", "2027-01-08", "2026-12"),
])
def test_period_fallbacks(text, published_at, period):
    assert parse(text, published_at).period == period


def test_last_month_needs_a_posting_date():
    """Without one (an article whose date stamp wasn't found), "минулий
    місяць" dates nothing."""
    assert parse("Загалом за минулий місяць воїни знешкодили").period is None


def test_the_largest_kia_figure_is_the_months():
    got = _by_cat(parse("добовий рекорд — майже 1200 окупантів. За місяць — 18 533 загарбників"))
    assert got["enemy_casualties"] == (18_533, "exact")
