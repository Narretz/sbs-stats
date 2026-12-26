"""
Unit tests for the @GeneralStaffZSU parser.

These lock in the wording variants we've already taught the parser to
handle. Each test case is keyed (in a comment) to a real msg id in the
archive so a regression is easy to investigate.

Run with: pytest -v test_scrape_general_staff.py
"""
import logging
from datetime import datetime
from types import SimpleNamespace

import pytest

import check_db
import scrape_general_staff as gs


def _msg(text: str, mid: int = 1, posted_utc: str = "2026-05-01T19:00:00+00:00"):
    """Build a minimal stand-in for a Telethon Message."""
    return SimpleNamespace(id=mid, date=datetime.fromisoformat(posted_utc), text=text)


def _wrap_evening(body: str) -> str:
    """Wrap a body fragment in a plausible 22:00 evening report."""
    return (
        "Оперативна інформація станом на 22:00 01.05.2026 щодо російського вторгнення\n"
        "Загалом від початку цієї доби відбулося 100 бойових зіткнень.\n"
        f"{body}\n"
        "На Покровському напрямку відбито атаки."
    )


# ---------------------------------------------------------------------------
# is_operational_report — the gating filter
# ---------------------------------------------------------------------------

class TestGate:
    def test_morning_daily(self):
        text = (
            "Оперативна інформація станом на 08:00 02.05.2026 щодо російського вторгнення\n"
            "Загалом протягом минулої доби зафіксовано 138 бойових зіткнень."
        )
        assert gs.is_operational_report(text)

    def test_evening_same_day(self):
        text = (
            "Оперативна інформація станом на 22:00 01.05.2026 щодо російського вторгнення\n"
            "Загалом від початку цієї доби відбулося 114 бойових зіткнень."
        )
        assert gs.is_operational_report(text)

    def test_midday_compound_spelling(self):
        # msg 38983 — short midday update using compound "боєзіткнення"
        text = (
            "Оперативна інформація станом на 16:00 22.05.2026 щодо російського вторгнення\n"
            "Від початку доби агресор 54 рази атакував позиції Сил оборони.\n"
            "На Покровському напрямку триває одне боєзіткнення."
        )
        assert gs.is_operational_report(text)

    def test_neuter_singular(self):
        # msg 38098 — "141 бойове зіткнення"
        text = (
            "Оперативна інформація станом на 08:00 03.05.2026 щодо російського вторгнення\n"
            "Загалом протягом минулої доби зафіксовано 141 бойове зіткнення."
        )
        assert gs.is_operational_report(text)

    def test_bare_mynuloi_doby_without_engagements(self):
        # kmu.gov.ua republication of the 06:00 03.05.2023 report: counts
        # "понад 30 атак", not engagements, and says only "Минулої доби" —
        # no "протягом" before it.
        text = (
            "Оперативна інформація Генерального Штабу Збройних Сил України "
            "станом на 06:00 03.05.2023 щодо російського вторгнення\n"
            "Минулої доби противник завдав 3 ракетних, 39 авіаційних ударів та "
            "здійснив 63 обстріли з реактивних систем залпового вогню."
        )
        assert gs.is_operational_report(text)

    def test_non_report_short(self):
        assert not gs.is_operational_report("Героям слава!")

    def test_non_report_announcement(self):
        # Sample of the kind of post the channel publishes alongside reports.
        text = "Слава Україні! Приєднуйтеся до Сил оборони — деталі за посиланням."
        assert not gs.is_operational_report(text)

    def test_non_report_specialised_no_snapshot_header(self):
        # msg 19345 — "Оперативна інформація про ведення бойових дій в зоні
        # відповідальності ОСУВ 'Хортиця': Курахове." Says "Оперативна
        # інформація" but has no "станом на HH:MM …" header. Not a daily
        # situation report.
        text = (
            "Оперативна інформація про ведення бойових дій в зоні "
            "відповідальності ОСУВ 'Хортиця': Курахове.\n"
            "Від початку доби в районі Курахового відбулося 10 боєзіткнень."
        )
        assert not gs.is_operational_report(text)

    def test_2024_markdown_bold_header(self):
        # Late-2024 posts wrapped the header in **bold**. The gate must
        # still accept them.
        text = (
            "**Оперативна інформація станом на 08.00 01.11.2024 щодо "
            "російського вторгнення**\n"
            "Загалом, протягом минулої доби зафіксовано **170 бойових зіткнень.**\n"
            "На **Покровському напрямку** триває одне боєзіткнення."
        )
        assert gs.is_operational_report(text)

    def test_non_report_press_statement(self):
        # msg 23523 — Kursk operation press statement. Mentions "бойове
        # зіткнення" and "Від початку доби" in narrative prose but never says
        # "Оперативна інформація". Real situation reports always start with
        # that phrase, so the gate must reject this.
        text = (
            "Повідомлення представників вищого командування країни-агресорки "
            "про нібито завершення бойових дій не відповідають дійсності. "
            "Оборонна операція Сил оборони України триває. "
            "Від початку доби в операційній зоні відбито п'ять штурмових дій "
            "противника, ще одне таке бойове зіткнення наразі триває."
        )
        assert not gs.is_operational_report(text)

    def test_non_report_commander_quote(self):
        # msg 30252 — a Сирський quote about the Pokrovsk operation. Mentions
        # "протягом минулої доби" and quotes "станом на 06.00 13 жовтня 2025"
        # inside a parenthetical, but never says "Оперативна інформація".
        # Not a situation report and must not be classified as one.
        text = (
            "Попри невдалі намагання ворога просунутися на деяких напрямках, "
            "нашими воїнами протягом минулої доби проведено пошук та знищення противника...\n"
            "Довідково: Загалом за час Добропільської операції, станом на 06.00 "
            "13 жовтня 2025 року, звільнено 182.4 кв км. - Головнокомандувач ЗС України"
        )
        assert not gs.is_operational_report(text)


# ---------------------------------------------------------------------------
# _parse_snapshot — date / snapshot_at / header-typo detection
# ---------------------------------------------------------------------------

class TestSnapshot:
    def test_dotted_numeric_morning_shifts_back(self):
        text = (
            "Оперативна інформація станом на 08:00 02.05.2026 щодо російського вторгнення\n"
            "Загалом протягом минулої доби зафіксовано 100 бойових зіткнень."
        )
        msg_date = datetime.fromisoformat("2026-05-02T05:01:00+00:00")
        date, snap, note = gs._parse_snapshot(text, msg_date)
        assert date == "2026-05-01"
        assert snap == "2026-05-02T08:00:00"
        assert note is None

    def test_dotted_numeric_evening_same_day(self):
        text = (
            "Оперативна інформація станом на 22:00 01.05.2026 щодо російського вторгнення\n"
            "Загалом від початку цієї доби відбулося 100 бойових зіткнень."
        )
        msg_date = datetime.fromisoformat("2026-05-01T19:00:00+00:00")
        date, snap, _ = gs._parse_snapshot(text, msg_date)
        assert date == "2026-05-01"
        assert snap == "2026-05-01T22:00:00"

    def test_midday_same_day(self):
        text = (
            "Оперативна інформація станом на 16:00 22.05.2026 щодо російського вторгнення\n"
            "Від початку доби агресор 50 разів атакував."
        )
        msg_date = datetime.fromisoformat("2026-05-22T13:00:00+00:00")
        date, snap, _ = gs._parse_snapshot(text, msg_date)
        assert date == "2026-05-22"
        assert snap == "2026-05-22T16:00:00"

    def test_ukrainian_month_format(self):
        # Older posts use the Ukrainian-month form.
        text = "Оперативна інформація станом на 22:00 9 травня 2026 щодо вторгнення."
        msg_date = datetime.fromisoformat("2026-05-09T19:00:00+00:00")
        date, snap, _ = gs._parse_snapshot(text, msg_date)
        assert date == "2026-05-09"
        assert snap == "2026-05-09T22:00:00"

    def test_dot_separator_in_time(self):
        # msg 34730: "16.00" instead of "16:00".
        text = "Оперативна інформація станом на 16.00 06.02.2026 щодо вторгнення."
        msg_date = datetime.fromisoformat("2026-02-06T13:12:00+00:00")
        date, snap, _ = gs._parse_snapshot(text, msg_date)
        assert snap == "2026-02-06T16:00:00"
        assert date == "2026-02-06"

    def test_header_typo_detected_and_corrected(self):
        # msg 37065 reality: posted 09 Apr morning, header claims 08.04.2026.
        text = (
            "Оперативна інформація станом на 08:00 08.04.2026 щодо російського вторгнення\n"
            "Загалом протягом минулої доби зафіксовано 100 бойових зіткнень."
        )
        msg_date = datetime.fromisoformat("2026-04-09T05:02:00+00:00")
        date, snap, note = gs._parse_snapshot(text, msg_date)
        # Snapshot rewritten to 09 Apr; morning shift takes the report day to 08 Apr.
        assert snap == "2026-04-09T08:00:00"
        assert date == "2026-04-08"
        assert note is not None and "header_typo" in note

    def test_late_post_across_midnight_is_not_a_typo(self):
        # msg 28416: 22:00 29-Aug report posted 00:03 Kyiv on 30-Aug (only
        # 2h late). The header is correct — the typo detector mustn't fire
        # just because the post crossed the midnight boundary.
        text = (
            "Оперативна інформація станом на 22:00 29.08.2025 щодо російського вторгнення\n"
            "Загалом від початку цієї доби відбулося 100 бойових зіткнень."
        )
        msg_date = datetime.fromisoformat("2025-08-29T21:03:00+00:00")  # 00:03 Kyiv 30-Aug
        date, snap, note = gs._parse_snapshot(text, msg_date)
        assert snap == "2025-08-29T22:00:00"
        assert date == "2025-08-29"
        assert note is None

    def test_no_header_returns_nones(self):
        date, snap, note = gs._parse_snapshot("not a report", datetime.now().astimezone())
        assert date is None and snap is None and note is None


# ---------------------------------------------------------------------------
# parse_summary — combat_engagements variants
#
# Every variant we've encountered in the wild, locked in so future regex
# tweaks don't silently drop one.
# ---------------------------------------------------------------------------

class TestCombatEngagements:
    def _parse(self, body: str, hour: str = "08:00", header_date: str = "01.05.2026"):
        # Trailing per-direction line gives the gate a "боєзіткнен" match so
        # any body phrasing (digit aggregate, midday "ворог N разів", ...)
        # still passes is_operational_report.
        text = (
            f"Оперативна інформація станом на {hour} {header_date} щодо російського вторгнення\n"
            f"{body}\n"
            "На Покровському напрямку триває одне боєзіткнення."
        )
        return gs.parse_summary(text, _msg(text))

    def test_daily_aggregate(self):
        # msg 38052
        s = self._parse("Загалом протягом минулої доби зафіксовано 138 бойових зіткнень.")
        assert s.combat_engagements == 138

    def test_neuter_singular(self):
        # msg 38098: "141 бойове зіткнення"
        s = self._parse("Загалом протягом минулої доби зафіксовано 141 бойове зіткнення.")
        assert s.combat_engagements == 141

    def test_evening_from_start_of_day(self):
        s = self._parse(
            "Загалом від початку цієї доби відбулося 114 бойових зіткнень.",
            hour="22:00",
        )
        assert s.combat_engagements == 114

    def test_midday_agressor_atakuvav(self):
        # msg 38983
        s = self._parse(
            "Від початку доби агресор 54 рази атакував позиції Сил оборони.",
            hour="16:00",
        )
        assert s.combat_engagements == 54

    def test_midday_okupanty_atakuvaly(self):
        # msg 35273
        s = self._parse(
            "Від початку доби загалом окупанти атакували 75 разів.",
            hour="16:00",
        )
        assert s.combat_engagements == 75

    def test_midday_kilkist_stanovyt(self):
        # msg 38088
        s = self._parse(
            "Від початку доби кількість атак агресора становить 51.",
            hour="16:00",
        )
        assert s.combat_engagements == 51

    def test_midday_kilkist_rosijskogo_agresora(self):
        # msg 35700
        s = self._parse(
            "Від початку доби кількість атак російського агресора становить 56.",
            hour="16:00",
        )
        assert s.combat_engagements == 56

    def test_midday_kilkist_vzhe(self):
        # msg 36774
        s = self._parse(
            "Від початку доби кількість атак агресора вже становить 64.",
            hour="16:00",
        )
        assert s.combat_engagements == 64

    def test_midday_kilkist_uzhe(self):
        # msg 35658 — spelling variant of "вже"
        s = self._parse(
            "Від початку доби кількість атак агресора уже становить 48.",
            hour="16:00",
        )
        assert s.combat_engagements == 48

    def test_midday_vorozhykh_atak_skladaie(self):
        # msg 34840
        s = self._parse(
            "Від початку доби кількість ворожих атак складає 74.",
            hour="16:00",
        )
        assert s.combat_engagements == 74

    def test_midday_boеzitknen_skladaie(self):
        # msg 34953
        s = self._parse(
            "Від початку доби кількість боєзіткнень складає 60.",
            hour="16:00",
        )
        assert s.combat_engagements == 60

    def test_midday_zagalna_kilkist_stanovyt(self):
        # msg 35236
        s = self._parse(
            "На цей час загальна кількість бойових зіткнень становить 51.",
            hour="16:00",
        )
        assert s.combat_engagements == 51

    def test_midday_kilkist_with_adverbial_fill(self):
        # msg 33284: phrase between the noun and "становить".
        s = self._parse(
            "З початку доби загальна кількість бойових зіткнень "
            "уздовж усієї лінії фронту становить 45.",
            hour="16:00",
        )
        assert s.combat_engagements == 45

    # Spring 2023 gave the day's total as attacks, not engagements (until 11
    # May, and again 27 May – 1 Jun). Same quantity, older label — the series
    # runs straight through the switch (11 May: 44 attacks, 12 May: 47
    # engagements). Stored as combat_engagements with a note saying so.
    def _parse_2023(self, body: str):
        text = (
            "Оперативна інформація станом на 06:00 03.05.2023 щодо російського вторгнення\n"
            f"{body}\n"
            "На Покровському напрямку триває одне боєзіткнення."
        )
        # Posted 07:05 Kyiv, as the real report was — a header far from the
        # message date would be "corrected" as a typo and noted.
        return gs.parse_summary(text, _msg(text, posted_utc="2023-05-03T04:05:00+00:00"))

    def test_attacks_total_main_effort_dash(self):
        # 06:00 02.05.2023 (kmu.gov.ua)
        s = self._parse_2023(
            "Окупанти продовжують зосереджувати основні зусилля на веденні "
            "наступальних дій на Лиманському, Бахмутському, Авдіївському та "
            "Мар’їнському напрямках - відбито 41 атаку противника."
        )
        assert s.combat_engagements == 41
        assert s.notes == gs.ATTACKS_NOTE

    def test_attacks_total_approximate(self):
        # 06:00 05.05.2023: "близько 60"; 06:00 01.05.2023: "понад 36".
        s = self._parse_2023(
            "Противник зосереджує основні зусилля на веденні наступальних дій на "
            "Лиманському, Бахмутському та Мар’їнському напрямках, де, протягом "
            "доби, підрозділи сил оборони відбили близько 60 атак."
        )
        assert s.combat_engagements == 60
        assert s.notes == f"{gs.ATTACKS_NOTE}; {gs.APPROX_NOTE}"
        s = self._parse_2023(
            "Підрозділами сил оборони України протягом минулої доби відбито понад "
            "36 атак противника на зазначених ділянках фронту."
        )
        assert s.combat_engagements == 36

    def test_attacks_total_day_marker(self):
        # 06:00 28.05.2023 and 08.05.2023 — the late-May relapse and the
        # "Загалом" form.
        s = self._parse_2023("Протягом минулої доби підрозділи сил оборони відбили 19 ворожих атак.")
        assert s.combat_engagements == 19
        s = self._parse_2023(
            "Загалом, протягом минулої доби було відбито 42 атаки противника на "
            "зазначених ділянках фронту."
        )
        assert s.combat_engagements == 42

    def test_attacks_total_ignores_per_direction_counts(self):
        # A direction's own "відбили 12 атак" (06:00 29.05.2023) and a
        # sector sub-total (06:00 10.04.2023) are not the day's total.
        s = self._parse_2023(
            "На Мар’їнському напрямку наші захисники відбили 12 атак противника "
            "в районі міста Мар’їнка.\n"
            "Підрозділи сил оборони відбили понад 30 ворожих атак на зазначеній "
            "ділянці фронту.\n"
            "Минулої доби, лише в районі Мар’їнки військовослужбовцями Сил "
            "оборони було відбито близько 20 ворожих атак."
        )
        assert s.combat_engagements is None
        assert s.notes is None

    def test_attacks_total_never_beats_engagements(self):
        s = self._parse_2023(
            "Загалом, протягом минулої доби відбулось 47 бойових зіткнень. "
            "Протягом минулої доби підрозділи сил оборони відбили 19 ворожих атак."
        )
        assert s.combat_engagements == 47
        assert s.notes is None

    def test_daily_aggregate_compound_form(self):
        # msg 32131: "зафіксовано 201 боєзіткнення" (compound spelling in the
        # daily aggregate; earlier months alternate between this and the
        # separated form).
        s = self._parse("Загалом протягом минулої доби зафіксовано 201 боєзіткнення.")
        assert s.combat_engagements == 201

    def test_daily_aggregate_compound_with_z_pochatku_doby_prefix(self):
        # msg 27719: same compound form but the prefix is "З початку доби"
        # (not "Загалом").
        s = self._parse("З початку доби відбулося 122 боєзіткнення.", hour="22:00")
        assert s.combat_engagements == 122

    def test_daily_aggregate_compound_with_comma_after_zagalom(self):
        # msg 27017 / 27108: "Загалом, протягом минулої доби зафіксовано N
        # боєзіткнення" — comma after Загалом, which broke the \s+ anchor.
        s = self._parse(
            "Загалом, протягом минулої доби зафіксовано 191 боєзіткнення."
        )
        assert s.combat_engagements == 191

    def test_daily_aggregate_word_form_count(self):
        # msg 24737: "Загалом від початку доби відбулося сто бойових
        # зіткнень" — count spelled as a word ("сто" = 100). Rare but real.
        s = self._parse(
            "Загалом від початку доби відбулося сто бойових зіткнень.",
            hour="16:00",
        )
        assert s.combat_engagements == 100

    def test_part_column_populated_for_part1(self):
        text = (
            "Оперативна інформація станом на 08.00 18.11.2024 щодо "
            "російського вторгнення (1/2)\n"
            "Загалом, протягом минулої доби зафіксовано 149 бойових зіткнень.\n"
            "На Покровському напрямку триває одне боєзіткнення."
        )
        s = gs.parse_summary(text, _msg(text, mid=18747))
        assert s.part == "1/2"
        assert s.combat_engagements == 149  # part 1 still has the aggregate

    def test_part_column_populated_for_continuation(self):
        text = (
            "Оперативна інформація станом на 08.00 18.11.2024 щодо "
            "російського вторгнення (2/2)\n"
            "На Покровському напрямку відбулось 33 боєзіткнення."
        )
        s = gs.parse_summary(text, _msg(text, mid=18748))
        assert s.part == "2/2"
        assert s.combat_engagements is None  # continuation: no aggregate

    def test_part_column_null_for_single_part(self):
        text = (
            "Оперативна інформація станом на 22:00 01.05.2026 щодо російського вторгнення\n"
            "Загалом від початку цієї доби відбулося 100 бойових зіткнень.\n"
            "На Покровському напрямку триває одне боєзіткнення."
        )
        s = gs.parse_summary(text, _msg(text))
        assert s.part is None

    def test_multipart_continuation_combat_is_none(self):
        # msg 18113: a (2/2) part 2 has no global aggregate but does have
        # per-direction "N бойових зіткнень" lines. Branch 1a would otherwise
        # grab the first per-direction digit. Must skip combat extraction
        # entirely for continuation parts.
        text = (
            "Оперативна інформація станом на 22.00 20.10.2024 щодо "
            "російського вторгнення (2/2)\n"
            "Найгарячіше зараз на Курахівському напрямку, на цей час доби "
            "нараховується 53 бойових зіткнення.\n"
            "На Времівському напрямку відбулося 11 боєзіткнень."
        )
        msg = _msg(text, mid=18113)
        # Gate accepts (it's still an operational report), but combat must be None.
        s = gs.parse_summary(text, msg)
        assert s is not None
        assert s.combat_engagements is None

    def test_midday_kilkist_word_fill_extended(self):
        # msg 16055: "Кількість бойових зіткнень по всій лінії фронту на цей
        # час складає 81" — 6 words between the noun and the verb (was 5
        # max before).
        s = self._parse(
            "Кількість бойових зіткнень по всій лінії фронту на цей час складає 81.",
            hour="16:00",
        )
        assert s.combat_engagements == 81

    def test_midday_kilkist_with_comma_and_ponad(self):
        # msg 15916: "Кількість бойових зіткнень по всій лінії фронту
        # зросла, і складає понад 90" — comma in the fill, "понад" before
        # the digit.
        s = self._parse(
            "Кількість бойових зіткнень по всій лінії фронту зросла, і складає понад 90.",
            hour="16:00",
        )
        assert s.combat_engagements == 90

    def test_midday_kilkist_vorozhykh_diy(self):
        # msg 16101: "загальна кількість ворожих наступальних та штурмових
        # дій вже зросла до 62" — new noun phrase: "ворожих <adj> та <adj> дій".
        s = self._parse(
            "На цей час загальна кількість ворожих наступальних та штурмових дій "
            "вже зросла до 62.",
            hour="16:00",
        )
        assert s.combat_engagements == 62

    def test_midday_okupanty_zdiisnyly_sprob(self):
        # msg 16316: "Загалом на цей час окупанти здійснили 83 спроб" —
        # new verb/noun combo for branch 3.
        s = self._parse(
            "Загалом на цей час окупанти здійснили 83 спроб витіснити наших воїнів.",
            hour="16:00",
        )
        assert s.combat_engagements == 83

    def test_multipart_square_brackets(self):
        # msgs 15895/15896/16070: header uses [1/2] / [2/2] instead of (1/2).
        text = (
            "Оперативна інформація станом на 8.00 03.07.2024 щодо "
            "російського вторгнення [1/2]\n"
            "Протягом минулої доби зафіксовано 158 бойових зіткнень.\n"
            "На Покровському напрямку триває одне боєзіткнення."
        )
        s = gs.parse_summary(text, _msg(text, mid=15895))
        assert s.part == "1/2"
        assert s.combat_engagements == 158

    def test_midday_kilkist_with_adjective(self):
        # msg 17760: "На цей час кількість сьогоднішніх бойових зіткнень
        # зросла до 88" — an adjective ("сьогоднішніх") sits between
        # "кількість" and the noun phrase.
        s = self._parse(
            "На цей час кількість сьогоднішніх бойових зіткнень зросла до 88.",
            hour="16:00",
        )
        assert s.combat_engagements == 88

    def test_midday_zrosla_do_verb(self):
        # msgs 20188 / 20243 / 20265 / 20350 / 20376 / 21498 — early-2025
        # 16:00 posts use the verb "зросла до" ("has risen to") instead of
        # становить/складає.
        s = self._parse(
            "З початку доби загальна кількість бойових зіткнень "
            "вздовж усієї лінії фронту зросла до 82.",
            hour="16:00",
        )
        assert s.combat_engagements == 82

    def test_morning_aggregate_with_vchora_prefix(self):
        # msg 21220: morning aggregate uses "Вчора відбулось N боєзіткнення"
        # (no Загалом/З/Від prefix; "Вчора" plays the same role).
        s = self._parse("Вчора відбулось 121 боєзіткнення.")
        assert s.combat_engagements == 121

    def test_2024_bolded_digit_in_separated_aggregate(self):
        # msg 18834: "Протягом минулої доби відбулось **190** бойових
        # зіткнень" — the digit itself is bolded. Strip ** first, then 1a
        # catches it.
        s = self._parse("Протягом минулої доби відбулось **190** бойових зіткнень.")
        assert s.combat_engagements == 190

    def test_midday_za_sjogodni_vorozhykh_atak(self):
        # msg 17362: "За сьогодні відбулося 123 ворожих атаки" — a Sep-2024
        # midday phrasing with both a new prefix ("За сьогодні") and a new
        # noun ("ворожих атак").
        s = self._parse("За сьогодні відбулося 123 ворожих атаки.", hour="16:00")
        assert s.combat_engagements == 123

    def test_2024_bolded_verb_in_kilkist_form(self):
        # msg 18860: "З початку доби **загальна кількість бойових зіткнень**
        # вздовж усієї лінії фронту **зросла до 125**" — verb is bolded.
        s = self._parse(
            "З початку доби **загальна кількість бойових зіткнень** "
            "вздовж усієї лінії фронту **зросла до 125**.",
            hour="16:00",
        )
        assert s.combat_engagements == 125

    def test_daily_aggregate_compound_does_not_match_per_direction(self):
        # Regression: a per-direction "На X напрямку відбулось N боєзіткнень"
        # line must NOT trigger the compound-form aggregate branch even when
        # the post also contains "З початку доби" somewhere.
        s = self._parse(
            "З початку доби загальна кількість бойових зіткнень "
            "уздовж усієї лінії фронту становить 45.\n"
            "На Гуляйпільському напрямку відбулось 14 боєзіткнень в районі населеного пункту Солодке.",
            hour="16:00",
        )
        assert s.combat_engagements == 45

    def test_daily_aggregate_does_not_match_per_direction_mid_sentence(self):
        # msg 25671 regression: per-direction mini-aggregates use the same
        # phrasing mid-sentence ("На X напрямках з початку доби відбулося
        # дев'ять боєзіткнень"). The global aggregate must win — line-start
        # anchoring is what disambiguates them.
        s = self._parse(
            "Станом на цей час загальна кількість бойових зіткнень становить 88.\n"
            "Сьогодні постраждали населені пункти.\n"
            "На Північно-Слобожанському і Курському напрямках з початку доби "
            "відбулося дев'ять боєзіткнень.",
            hour="16:00",
        )
        assert s.combat_engagements == 88

    def test_midday_vorog_instead_of_agresor(self):
        # msg 32565: midday uses "ворог" instead of "агресор".
        s = self._parse(
            "На даний час ворог 95 разів атакував позиції Сил оборони.",
            hour="16:00",
        )
        assert s.combat_engagements == 95

    def test_midday_vorog_singular_raz(self):
        # msg 32611: "ворог 71 раз атакував" — singular "раз" (no suffix).
        s = self._parse(
            "На даний час ворог 71 раз атакував позиції Сил оборони.",
            hour="16:00",
        )
        assert s.combat_engagements == 71

    def test_evening_protyvnyk_instead_of_agresor(self):
        # msgs 43273, 43280 (22:00, 24-25 Dec 2026, under the declared
        # ceasefire): the total's subject is "противник". Per-direction lines
        # use the same subject but end "позиції наших підрозділів", which must
        # not be taken for the total.
        s = self._parse(
            "Попри оголошений режим припинення вогню, противник продовжує "
            "наступальні дії та удари по позиціях наших військ і населених пунктах.\n\n"
            "Загалом від початку цієї доби противник 38 разів атакував позиції "
            "Сил оборони України.\n\n"
            "Окупанти застосували для ураження 2949 дронів-камікадзе та здійснили "
            "144 обстріли населених пунктів і позицій наших військ.\n\n"
            "На Південно-Слобожанському напрямку противник п’ять разів атакував "
            "позиції наших підрозділів у районах населених пунктів Стариця та Охрімівка.",
            hour="22:00",
        )
        assert s.combat_engagements == 38

    def test_midday_does_not_overmatch_per_direction(self):
        # Regression: when the daily aggregate uses "кількість X становить N",
        # a per-direction "ворог N разів атакував позиції наших захисників"
        # line must NOT be picked up instead. (msg 33310 broke when "ворог"
        # was first added to the aggregate pattern.)
        s = self._parse(
            "З початку доби загальна кількість бойових зіткнень "
            "уздовж усієї лінії фронту становить 45.\n"
            "На Покровському напрямку сьогодні ворог 14 разів атакував "
            "позиції наших захисників у районах населених пунктів.",
            hour="16:00",
        )
        assert s.combat_engagements == 45

    def test_midday_dash_form(self):
        # msgs 15154, 15340: Jun-2024 dash form
        # "кількість бойових зіткнень на лінії [фронту|бойового зіткнення] - N"
        # — verb position taken by a bare " - ".
        s = self._parse(
            "Від початку доби загальна кількість бойових зіткнень "
            "на лінії бойового зіткнення - 59.",
            hour="13:30",
        )
        assert s.combat_engagements == 59

    def test_midday_dash_form_linii_frontu(self):
        # msg 15340 variant of the dash form: "на лінії фронту - 51".
        s = self._parse(
            "Загальна кількість бойових зіткнень на лінії фронту - 51.",
            hour="13:00",
        )
        assert s.combat_engagements == 51

    def test_midday_zbilshilas_do_verb(self):
        # msg 15710: new verb "збільшилась вже до" — "кількість бойових
        # зіткнень на всій лінії фронту збільшилась вже до 96".
        s = self._parse(
            "Кількість бойових зіткнень на всій лінії фронту збільшилась вже до 96.",
            hour="19:00",
        )
        assert s.combat_engagements == 96

    def test_midday_dosyahla_verb(self):
        # msg 15831: new verb "досягла" — "загальна кількість ворожих атак
        # на лінії бойового зіткнення досягла 73".
        s = self._parse(
            "Наразі загальна кількість ворожих атак на лінії бойового зіткнення досягла 73.",
            hour="13:00",
        )
        assert s.combat_engagements == 73

    def test_midday_zaharbnyky_atakuvaly_pozitsii(self):
        # msg 15275: "З початку доби російські загарбники 44 рази атакували
        # позиції українських захисників" — global aggregate using a new
        # subject ("загарбники") and a new suffix ("українських захисників").
        # Branch 2b anchors on "З/Від початку доби" at line start.
        s = self._parse(
            "З початку доби російські загарбники 44 рази атакували "
            "позиції українських захисників.",
            hour="13:30",
        )
        assert s.combat_engagements == 44

    def test_midday_zaharbnyky_tolerates_markdown_gap(self):
        # msg 15275 had `доби** російські` — markdown bolding splits the
        # whitespace between "доби" and "російські". Branch 2b uses [^\w]*
        # so the asterisks don't break the anchor.
        s = self._parse(
            "З початку доби** російські загарбники 44 рази атакували "
            "позиції українських захисників**.",
            hour="13:30",
        )
        assert s.combat_engagements == 44

    def test_zaharbnyky_does_not_overmatch_per_direction(self):
        # msgs 19258, 30651, 30724, 31850 regression: per-direction sections
        # often say "ворог N разів атакував позиції українських захисників".
        # Branch 2b must NOT fire on that — only on the global aggregate
        # that starts a paragraph with "З/Від початку доби".
        body = (
            "Загалом протягом минулої доби зафіксовано 150 бойових зіткнень.\n"
            "На Лиманському напрямку загарбники 30 разів атакували "
            "позиції українських захисників. Намагалися вклинитися "
            "в нашу оборону."
        )
        s = self._parse(body)
        assert s.combat_engagements == 150

    def test_midday_okupatsiyni_viyska_shturmuvaly(self):
        # msg 39353: "Від початку цієї доби окупаційні війська 77 разів
        # штурмували позиції наших захисників" — new subject ("окупаційні
        # війська"), verb ("штурмували"), and suffix ("наших захисників")
        # that branches 2/2b/2c don't cover. Branch 2d anchors on the
        # day-marker preamble.
        s = self._parse(
            "Від початку цієї доби окупаційні війська 77 разів штурмували "
            "позиції наших захисників.",
            hour="16:00",
        )
        assert s.combat_engagements == 77

    def test_midday_okupatsiyni_viyska_does_not_overmatch_per_direction(self):
        # Per-direction prose can mention "штурмували" / "наших захисників"
        # ("На X напрямку загарбники N разів штурмували …"). Branch 2d
        # anchors on "З/Від початку доби" at paragraph start, so a
        # per-direction line must not match — branch 4 picks up the global
        # aggregate above.
        body = (
            "Загальна кількість бойових зіткнень станом на цей час складає 88.\n"
            "На Покровському напрямку окупаційні війська 26 разів "
            "штурмували позиції наших захисників."
        )
        s = self._parse(body)
        assert s.combat_engagements == 88

    def test_midday_zbilshilasa_long_form(self):
        # msg 14631: "Кількість бойових зіткнень збільшилася до 12" —
        # long reflexive form (-ся) alongside the short -сь in branch 4.
        s = self._parse(
            "Кількість бойових зіткнень збільшилася до 12.",
            hour="17:00",
        )
        assert s.combat_engagements == 12

    def test_morning_protyvnyk_proviv_n_atak(self):
        # msg 14638: "За поточну добу противник провів 31 атаку позицій
        # наших військ на X, Y, Z напрямках" — new subject ("противник
        # провів") and noun ("N атак[у]"), anchored by branch 2c on
        # the day-marker preamble.
        s = self._parse(
            "За поточну добу противник провів 31 атаку позицій наших військ "
            "на Харківському, Куп'янському, Лиманському напрямках.",
            hour="10:00",
        )
        assert s.combat_engagements == 31

    def test_midday_okupanty_zdiisnyly_vzhe_potochnoyi_doby(self):
        # msg 14854: "Поточної доби окупанти здійснили вже 53 спроби
        # просунутись уперед" — branch 3b. The new branch 3b is restricted
        # to the "Поточної доби" preamble specifically because the more
        # common "З/Від початку доби" overlaps with per-direction usage.
        s = self._parse(
            "Поточної доби окупанти здійснили вже 53 спроби просунутись уперед.",
            hour="17:00",
        )
        assert s.combat_engagements == 53

    def test_midday_okupanty_zdiisnyly_vzhe_does_not_match_z_pochatku_doby(self):
        # Regression for msg 15811's per-direction false-positive:
        # "На Покровському напрямку … З початку доби окупанти здійснили
        # вже 28 спроб потіснити …" must NOT match branch 3b. The
        # surrounding text has a global aggregate that branch 4 catches.
        s = self._parse(
            "Кількість бойових зіткнень по всій лінії фронту зросла до 102.\n"
            "На Покровському напрямку найбільша кількість боєзіткнень. "
            "З початку доби окупанти здійснили вже 28 спроб потіснити наших захисників.",
            hour="16:00",
        )
        assert s.combat_engagements == 102

    def test_midday_verbless_stanom_na_zaraz(self):
        # msg 14881: "Загальна кількість бойових зіткнень станом на
        # зараз 73" — verbless nominal connector "станом на <word>".
        s = self._parse(
            "Загальна кількість бойових зіткнень станом на зараз 73.",
            hour="16:00",
        )
        assert s.combat_engagements == 73

    def test_midday_verbless_stanom_na_tsey_chas(self):
        # msg 15019: "Загальна кількість бойових зіткнень станом на зараз
        # зросла до 60" — covered by the existing "зросла до" verb option
        # plus extended "станом на" fill. Also a sanity check that the
        # multi-word "станом на цей час" form would work.
        s = self._parse(
            "Загальна кількість бойових зіткнень станом на цей час складає 60.",
            hour="16:00",
        )
        assert s.combat_engagements == 60

    def test_midday_zrosla_with_interjection(self):
        # msg 14961: "Кількість бойових зіткнень по всій лінії фронту
        # зросла ще на десять, до 67" — verb "зросла до" with an
        # interjection "ще на десять," between "зросла" and "до".
        s = self._parse(
            "Кількість бойових зіткнень по всій лінії фронту зросла ще на десять, до 67.",
            hour="16:00",
        )
        assert s.combat_engagements == 67

    def test_multipart_backslash_marker(self):
        # msg 15456: channel typo'd the multipart separator as a backslash
        # — "(1\\2)" instead of "(1/2)". Parser should still register the part.
        text = (
            "Оперативна інформація станом на 13.00 16.06.2024 щодо "
            "російського вторгнення. (1\\2)\n"
            "З початку доби загальна кількість бойових зіткнень "
            "збільшилась до 51.\n"
            "На Покровському напрямку триває одне боєзіткнення."
        )
        s = gs.parse_summary(text, _msg(text, mid=15456))
        assert s.part == "1/2"
        assert s.combat_engagements == 51


# ---------------------------------------------------------------------------
# parse_summary — other metrics
# ---------------------------------------------------------------------------

class TestMetrics:
    def _parse(self, body: str):
        text = _wrap_evening(body)
        return gs.parse_summary(text, _msg(text))

    def test_kabs_contracted_aviabomb(self):
        # msg 38052
        s = self._parse("Противник скинув 270 керованих авіабомб.")
        assert s.kabs_dropped == 270

    def test_kabs_accusative_singular(self):
        # msg 38096
        s = self._parse("Противник скинув 151 керовану авіабомбу.")
        assert s.kabs_dropped == 151

    def test_kabs_classic_long_form(self):
        s = self._parse("Скинув 312 керованих авіаційних бомб.")
        assert s.kabs_dropped == 312

    def test_kabs_bare_token(self):
        s = self._parse("Завдав авіаудару, скинувши 7 КАБ.")
        assert s.kabs_dropped == 7

    def test_kabs_word_forms(self):
        # All four holes the single-token `(\w+)` capture had: an apostrophe
        # inside the number word, a compound, a hedge in front of it, filler
        # between the verb and the count, and the plural verb.
        for body, expected in [
            ("Ворог скинувши дев’ять керованих авіаційних бомб.", 9),
            ("Ворог скинувши сорок дев’ять керованих авіаційних бомб.", 49),
            ("Ворог скинув понад сто керованих авіабомб.", 100),
            ("Ворог застосувавши при цьому одну керовану авіабомбу.", 1),
            ("Загарбники скинули десять керованих авіаційних бомб.", 10),
            ("Ворог задіяв двадцять дві керовані бомби.", 22),
        ]:
            assert self._parse(body).kabs_dropped == expected, body

    def test_mlrs_en_dash_and_iz(self):
        # msg 38052
        s = self._parse(
            "Здійснив 3000 обстрілів, зокрема 42 – із реактивних систем залпового вогню."
        )
        assert s.mlrs_shellings == 42

    def test_mlrs_classic_rszv(self):
        s = self._parse("У тому числі 8 — з РСЗВ.")
        assert s.mlrs_shellings == 8

    def test_mlrs_with_obstrily_vidbulysia(self):
        # msg 39635 — noun + verb between the count and "з реактивних systems"
        s = self._parse(
            "Здійснили 3204 обстріли позицій наших військ, із яких 45 "
            "обстрілів відбулися з реактивних систем залпового вогню."
        )
        assert s.mlrs_shellings == 45

    def test_mlrs_word_subcount_beats_the_shellings_total(self):
        # msg 25783 — the sub-count is a WORD, so the nearest DIGIT is the
        # shellings total. Reading it stored "every shelling was an MLRS
        # shelling" on 176 rows.
        s = self._parse(
            "Здійснив 155 обстрілів, шість із яких – із реактивних систем "
            "залпового вогню."
        )
        assert s.shellings == 155
        assert s.mlrs_shellings == 6

    def test_mlrs_word_subcount_after_connector(self):
        for body, expected in [
            ("Здійснив 119 обстрілів, зокрема чотири - із реактивних систем.", 4),
            ("Здійснив 112 обстрілів, з яких вісім з реактивних систем.", 8),
            ("Здійснив 92 обстріли, три з яких – із застосуванням РСЗВ.", 3),
        ]:
            assert self._parse(body).mlrs_shellings == expected, body

    def test_mlrs_narrow_nbsp_total_is_not_the_subcount(self):
        # msg 30315 — same shape, but the total carries a U+202F separator.
        # Before `_digits` learned that separator the wrong value was
        # discarded by accident; now it has to be rejected on purpose.
        s = self._parse(
            "Здійснив 4 979 обстрілів, з них понад сто — із реактивних систем "
            "залпового вогню."
        )
        assert s.mlrs_shellings == 100

    def test_mlrs_ignores_equipment_loss_list(self):
        # msg 20203 — "одну РСЗВ" here is one MLRS DESTROYED, in the losses
        # list. Without the required "з/із" the anchor read the neighbouring
        # "39 артилерійських систем" as the day's MLRS shelling count.
        s = self._parse(
            "Ворог втратив три танки, 11 бойових броньованих машин, "
            "39 артилерійських систем, одну РСЗВ."
        )
        assert s.mlrs_shellings is None

    def test_air_strikes_genitive_singular(self):
        # msg 38719
        s = self._parse("Противник завдав 51 авіаційного удару.")
        assert s.air_strikes == 51

    def test_air_strikes_plural(self):
        s = self._parse("Противник завдав 89 авіаційних ударів.")
        assert s.air_strikes == 89

    def test_air_strikes_contraction(self):
        # "авіаудар" — the channel's default wording through 2024, and still a
        # fallback. Missing it cost 216 of 410 checked 2024 reports.
        for body, expected in [
            ("Противник завдав по території України 56 авіаударів.", 56),
            ("Ворог завдав 42 авіаудари, скинувши 61 КАБ.", 42),
            ("Ворог завдав 61 авіаудар.", 61),
        ]:
            assert self._parse(body).air_strikes == expected, body

    def test_air_strikes_typo_in_the_stem(self):
        # msg 34389 — "41 авіаційниого удару", a typo in the source.
        s = self._parse("Вчора загарбники завдали 41 авіаційниого удару.")
        assert s.air_strikes == 41

    def test_air_strikes_number_word_with_an_apostrophe(self):
        # msg 43217 (22:00 16.12.2026) — "дев’ять" carries a typographic
        # apostrophe, and a bare `\w+` capture stopped at it, so the 22:00
        # report stored no air-strike count. Every apostrophe variant the
        # channel uses must read the same.
        for apos in ("’", "'", "ʼ"):
            body = (
                f"Противник завдав дев{apos}ять авіаційних ударів, скинув 21 "
                "керовану авіабомбу."
            )
            assert self._parse(body).air_strikes == 9, body

    def test_air_strikes_apostrophe_word_not_taken_from_a_sector_paragraph(self):
        # msg 23106 (16:00 14.04.2025) — the archive's apostrophe number words
        # before "авіаційних ударів" are all sector counts like this one. The
        # aggregate branch excludes a Kursk paragraph; the unanchored fallback
        # must not read it instead, or 9 becomes the day's total.
        text = (
            "Оперативна інформація станом на 16:00 14.04.2025 щодо російського вторгнення\n"
            "Загалом з початку доби відбулося 70 бойових зіткнень.\n"
            "На Курському напрямку з початку доби відбулося 12 боїв, три з яких "
            "тривають дотепер. Крім того, ворог завдав дев’ять авіаційних ударів, "
            "скинувши 23 керовані бомби.\n"
            "На Покровському напрямку відбито атаки."
        )
        assert gs.parse_summary(text, _msg(text)).air_strikes is None

    def test_air_strikes_apostrophe_word_not_taken_from_a_continuation_line(self):
        # msg 16485 (16:00 03.08.2024) — a "Також …" line carries on the sector
        # paragraph above it, so its "п’ять авіаударів" is Pokrovsk's, not the
        # day's. Every archived apostrophe hit on an aggregate-looking line is
        # this shape.
        text = (
            "Оперативна інформація станом на 16:00 03.08.2024 щодо російського вторгнення\n"
            "Загалом з початку доби відбулося 80 бойових зіткнень.\n"
            "На Покровському напрямку Сили оборони відбили 16 атак.\n"
            "Також ворог завдав п’ять авіаударів у районі Гродівки.\n"
            "На Курахівському напрямку відбито атаки."
        )
        assert gs.parse_summary(text, _msg(text)).air_strikes is None

    def test_air_strikes_contraction_not_taken_from_a_direction_paragraph(self):
        # The contraction is also how per-direction paragraphs phrase it, so
        # it is read only from an aggregate paragraph. Here the only
        # "авіаудари" in the post is a Toretsk-sector one — 2 is that sector's
        # count, not the day's.
        text = (
            "Оперативна інформація станом на 22:00 01.05.2026 щодо російського вторгнення\n"
            "Загалом від початку цієї доби відбулося 100 бойових зіткнень.\n"
            "На Торецькому напрямку противник завдав два авіаудари.\n"
            "На Покровському напрямку відбито атаки."
        )
        assert gs.parse_summary(text, _msg(text)).air_strikes is None

    def test_air_strikes_long_form_still_read_anywhere(self):
        # The long form keeps its original unanchored behaviour — narrowing it
        # too would drop 187 reports that resolve today.
        text = (
            "Оперативна інформація станом на 22:00 01.05.2026 щодо російського вторгнення\n"
            "На Покровському напрямку триває одне боєзіткнення.\n"
            "Противник завдав 89 авіаційних ударів."
        )
        assert gs.parse_summary(text, _msg(text)).air_strikes == 89

    def test_missile_strikes_word_form(self):
        # msg 38098
        s = self._parse("Вчора противник завдав одного ракетного удару.")
        assert s.missile_strikes == 1

    def test_missile_strikes_apostrophe_word(self):
        # 2024-05-19: "завдав п'ять ракетних ударів" — apostrophe number word
        # the old `(\w+)` capture stopped at.
        s = self._parse("Вчора противник завдав п'ять ракетних ударів.")
        assert s.missile_strikes == 5

    def test_missile_strikes_singular_no_number(self):
        # 2026-08-10: the GS dropped the "одного" — "завдав  ракетного удару"
        # (note the double space). Singular form ⇒ exactly one strike.
        s = self._parse(
            "Вчора противник завдав  ракетного удару із застосуванням однієї ракети."
        )
        assert s.missile_strikes == 1
        assert s.missiles_used == 1

    def test_missile_strikes_doubled_verb_typo(self):
        # 2026-03-08: "завдавав одного ракетного удару" — verb typo; the count
        # is still adjacent to the strike noun.
        s = self._parse("Вчора противник завдавав одного ракетного удару.")
        assert s.missile_strikes == 1

    def test_missile_strikes_shared_noun_coordination(self):
        # The dominant 2024–2025 form: "N ракетних та M авіаційних ударів" —
        # the noun "ударів" is shared, so "ракетних" has no "удар" beside it.
        s = self._parse("Вчора противник завдав два ракетних та 64 авіаційних ударів.")
        assert s.missile_strikes == 2
        assert s.air_strikes == 64

    def test_missile_strikes_shared_noun_word_air(self):
        # 2025-09-03: both counts word-form, connector "та".
        s = self._parse("Противник завдав три ракетних та три авіаційні удари.")
        assert s.missile_strikes == 3

    def test_missile_strikes_shared_noun_connector_i(self):
        # Connector "і" instead of "та" (2025-04-10 etc.).
        s = self._parse("Противник завдав двох ракетних і 106 авіаційних ударів.")
        assert s.missile_strikes == 2

    def test_missile_strikes_shared_noun_comma(self):
        # Spring/summer 2023 joins the two counts with a comma, ahead of the
        # MLRS clause (06:00 03.05.2023, 01.08.2023).
        s = self._parse(
            "Минулої доби противник завдав 3 ракетних, 39 авіаційних ударів та "
            "здійснив 63 обстріли з реактивних систем залпового вогню."
        )
        assert s.missile_strikes == 3
        assert s.air_strikes == 39
        s = self._parse("Ворог завдав 1 ракетного, 49 авіаційних ударів та здійснив 33 обстріли.")
        assert s.missile_strikes == 1
        assert s.air_strikes == 49

    def test_missile_strikes_shared_noun_singular(self):
        # msg 19326 — singular "одного ракетного" with the shared noun. The
        # singular inference wants "ракетного удар" adjacent, so it misses this.
        s = self._parse("Загарбники завдали одного ракетного та 51 авіаційний удар.")
        assert s.missile_strikes == 1
        s = self._parse("Противник завдав 1 ракетного та 57 авіаційних ударів.")
        assert s.missile_strikes == 1

    def test_missile_strikes_behind_air_clause(self):
        # The missile count can sit behind another clause — its number is still
        # adjacent to "ракетного удару", so dropping the "завдав" anchor catches
        # it. (When each clause keeps its own noun, air_strikes parses too.)
        s = self._parse("Противник завдав 60 авіаційних ударів та одного ракетного удару.")
        assert s.missile_strikes == 1
        assert s.air_strikes == 60

    def test_missile_strikes_not_tripped_by_threat_mention(self):
        # A "загроза ракетного удару" (threat) with no "завдав" must not be read
        # as an actual strike.
        s = self._parse("Зберігається загроза ракетного удару по тилових районах.")
        assert s.missile_strikes is None

    def test_missiles_used_word_form(self):
        # msg 38098
        s = self._parse(
            "Завдав одного ракетного удару із застосуванням однієї ракети."
        )
        assert s.missiles_used == 1

    def test_missiles_used_verb_form(self):
        # The common phrasing the instrumental-only pattern missed: the count
        # follows the VERB застосував/застосувавши, not "застосуванням".
        # 2026-08-03: "завдав двох ракетних ударів, застосував три ракети".
        s = self._parse("Завдав двох ракетних ударів, застосував три ракети.")
        assert s.missile_strikes == 2
        assert s.missiles_used == 3

    def test_missiles_used_verb_form_singular(self):
        # 2026-08-06: "застосувавши одну ракету".
        s = self._parse("Завдав одного ракетного удару, застосувавши одну ракету.")
        assert s.missiles_used == 1

    def test_missiles_used_apostrophe_word(self):
        # Number word carrying an apostrophe, genitive-plural noun ending.
        s = self._parse("Застосував дев'ять ракет по позиціях наших військ.")
        assert s.missiles_used == 9

    def test_missiles_used_not_confused_with_strikes(self):
        # "N ракетних ударів" is the STRIKE count — it must NOT leak into
        # missiles_used when no missile count is stated.
        s = self._parse("Учора противник завдав трьох ракетних ударів.")
        assert s.missile_strikes == 3
        assert s.missiles_used is None

    def test_missiles_used_digit_after_use_verb(self):
        # 2026-07-06: "застосував 71 ракету" (accusative singular ending -у).
        s = self._parse("Завдав одного ракетного удару, застосував 71 ракету.")
        assert s.missiles_used == 71

    def test_missiles_used_alternate_use_verb(self):
        # Rarer but real use verbs (використавши / випустив / задіявши).
        s = self._parse("Противник випустив 12 ракет по позиціях наших військ.")
        assert s.missiles_used == 12

    def test_missiles_used_ignores_destroyed_missiles(self):
        # The equipment-loss list counts enemy missiles DESTROYED by our forces
        # ("знешкоджено N ракет") — a bare noun with no use verb. It must NOT be
        # read as missiles used. Here the enemy launched (2 strikes) but the
        # report never states how many missiles, so missiles_used stays None.
        s = self._parse(
            "Завдав двох ракетних ударів. Також українські воїни знешкодили "
            "два танки, 13 ракет та 440 безпілотних літальних апаратів."
        )
        assert s.missile_strikes == 2
        assert s.missiles_used is None

    def test_missiles_used_split_ballistic_and_cruise(self):
        # 2026-08-20: the GS split missiles by type — ballistic stated WITHOUT a
        # count, cruise/aviation WITH one — and put the number next to the type
        # adjective, not next to "ракет". The count (44) is separated from the
        # use verb by the ballistic clause AND from "ракет" by
        # "крилатих/авіаційних", so the adjacent patterns miss it; the
        # launch-anchored fallback recovers it (a lower bound: the ballistic
        # count is unstated).
        s = self._parse(
            "Вчора агресор завдав одного ракетного удару, застосував ракети, "
            "які заходять на ціль по балістичній траєкторії, та 44 "
            "крилатих/авіаційних ракети повітряного, наземного та морського "
            "базування, здійснив 87 авіаційних ударів."
        )
        assert s.missile_strikes == 1
        assert s.missiles_used == 44

    def test_missiles_used_destroyed_cruise_not_counted(self):
        # A destroyed-missiles line that names the type ("знешкоджено N крилатих
        # ракет") must still NOT be read as missiles used: the fallback is
        # anchored on a launch verb (застосу…), which "знешкоджено" isn't.
        s = self._parse(
            "Завдав одного ракетного удару. Також знешкоджено 8 крилатих ракет."
        )
        assert s.missile_strikes == 1
        assert s.missiles_used is None

    def test_missiles_used_instrumental_word(self):
        # msg 42005 (2026-08-24): no use verb at all — the missile count
        # follows the strike count directly, in the instrumental case.
        s = self._parse(
            "Агресор завдав одного ракетного удару двома ракетами та здійснив "
            "58 авіаційних ударів."
        )
        assert s.missile_strikes == 1
        assert s.missiles_used == 2

    def test_missiles_used_instrumental_singular(self):
        # msg 36677 (2026-03-29): "однією ракетою", feminine singular.
        s = self._parse("Вчора противник завдав ракетного удару однією ракетою, 70 авіаційних ударів.")
        assert s.missiles_used == 1

    def test_missiles_used_instrumental_digit_after_comma(self):
        # msg 30358 (2025-10-16): digits, with a comma between the two counts.
        s = self._parse("Противник завдав двох ракетних ударів, 42 ракетами та 100 авіаційних ударів.")
        assert s.missile_strikes == 2
        assert s.missiles_used == 42

    def test_missiles_used_instrumental_needs_the_strike_anchor(self):
        # The instrumental noun alone is not enough: aviation's unguided rockets
        # ("завдавши ударів вісьмома некерованими ракетами", msg 18737) are fired
        # in a direction paragraph and are not the missile-strike figure.
        s = self._parse(
            "Ворог застосував штурмову авіацію, завдавши ударів вісьмома "
            "некерованими ракетами по району Новомаркове."
        )
        assert s.missiles_used is None

    def test_targets_destroyed_numbered_list(self):
        # 2026-08-01: sum every item; "один …" counts explicitly.
        s = self._parse(
            "За минулу добу авіація, ракетні війська і артилерія Сил оборони "
            "уразили 15 районів зосередження живої сили противника, один пункт "
            "управління БпЛА та один командно-спостережний пункт."
        )
        assert s.targets_destroyed == 17

    def test_targets_destroyed_ignores_an_enemy_strike_clause(self):
        # msg 14874 / 16013 — "уразили" is also how the report describes
        # RUSSIA hitting a Ukrainian town. Counting it here doesn't just
        # inflate the number, it credits the wrong side.
        for body in [
            "Ще одним КАБом російські терористи уразили Старицю.",
            "Зі сторони Бєлгорода (рф) терористи уразили Вовчанські Хутори "
            "керованою авіабомбою.",
        ]:
            assert self._parse(body).targets_destroyed is None, body

    def test_targets_destroyed_ignores_a_kab_strike_with_no_subject(self):
        # msg 15810 — no subject noun to catch it by; the guided bomb as the
        # instrument is the tell. Ukraine's tally never lists a KAB.
        s = self._parse(
            "Вовчанські Хутори уразили двома керованими авіаційними бомбами."
        )
        assert s.targets_destroyed is None

    def test_targets_destroyed_skips_air_defence_and_takes_the_real_clause(self):
        # msg 15958 — air defence counts drones shot down, a different series.
        # The clause after it is the one that belongs here.
        s = self._parse(
            "Цієї ночі захисники неба уразили 24 «шахеди» у Київській області. "
            "За минулу добу Сили оборони уразили п’ять районів зосередження."
        )
        assert s.targets_destroyed == 5

    def test_targets_destroyed_keeps_enemy_noun_as_a_previous_object(self):
        # msg 18146 — "…ОВТ противника І уразили два мости" is ours, with
        # "противника" belonging to the clause before. The subject test allows
        # no word between the enemy noun and the verb for exactly this reason.
        s = self._parse(
            "Вчора авіація, ракетні війська та артилерія Сил оборони завдали "
            "дев’ять ударів по районах зосередження особового складу та ОВТ "
            "противника і уразили два мости."
        )
        assert s.targets_destroyed == 2

    def test_targets_destroyed_implicit_one(self):
        # 2026-08-12: "склад боєприпасів" has no number — counts as one target.
        s = self._parse(
            "За минулу добу Сили оборони уразили вісім районів зосередження "
            "живої сили противника, три артилерійські системи та склад боєприпасів."
        )
        assert s.targets_destroyed == 12  # 8 + 3 + 1

    def test_targets_destroyed_missing_comma_two_counts(self):
        # 2026-08-17: a dropped comma puts two counts ("дві … один засіб ППО")
        # in one split item; both are summed.
        s = self._parse(
            "За минулу добу Сили оборони уразили два пункти управління, два "
            "райони зосередження живої сили противника, дві артилерійські "
            "системи один засіб ППО та п'ять пунктів управління безпілотними "
            "літальними апаратами."
        )
        assert s.targets_destroyed == 12  # 2 + 2 + (2+1) + 5

    def test_targets_destroyed_none_without_clause(self):
        s = self._parse("На Покровському напрямку тривають бойові дії.")
        assert s.targets_destroyed is None

    def test_targets_destroyed_contents_list_not_overcounted(self):
        # 2025-12-20: "район зосередження особового складу, озброєння і
        # військової техніки" is ONE concentration area listing its contents —
        # the commas/"і" separate contents, not targets. Only the area (1) and
        # the "один інший важливий об'єкт" (1) count → 2, not 4.
        s = self._parse(
            "За минулу добу Сили оборони уразили район зосередження особового "
            "складу, озброєння і військової техніки та один інший важливий "
            "об'єкт російських загарбників."
        )
        assert s.targets_destroyed == 2

    def test_kamikaze_drones_en_dash(self):
        # msg 38096 — "дронів–камікадзе" with U+2013
        s = self._parse("Задіяв для ураження 5360 дронів–камікадзе.")
        assert s.kamikaze_drones == 5360

    def test_kamikaze_drones_ascii_hyphen(self):
        s = self._parse("Застосував 9976 дронів-камікадзе.")
        assert s.kamikaze_drones == 9976

    def test_kamikaze_drones_singular_nominative(self):
        # msg 39486 — bare "дрон-камікадзе" with no plural suffix
        s = self._parse("Загарбники застосували 10221 дрон-камікадзе.")
        assert s.kamikaze_drones == 10221

    def test_kamikaze_drones_narrow_nbsp_thousands(self):
        # msg 31176 — the thousands separator is U+202F, not a plain space.
        # The regex always matched this; `int()` was what threw, and the
        # ValueError was swallowed as "no count found" (113 posts).
        s = self._parse(
            "Та залучив для ураження 6 184 дрони-камікадзе."
        )
        assert s.kamikaze_drones == 6184

    def test_kamikaze_drones_nbsp_and_plain_space_thousands(self):
        assert self._parse(
            "Залучив для ураження 4 082 дрони-камікадзе."
        ).kamikaze_drones == 4082
        assert self._parse(
            "Залучив для ураження 10 816 дронів-камікадзе."
        ).kamikaze_drones == 10816

    def test_kamikaze_drones_russian_spelling(self):
        # msg 42123 (2026-09-04) — the GS post itself misspells it with the
        # Russian «и». Matching only «камікадзе» dropped that day's count.
        s = self._parse(
            "Загарбники застосували 10 816 дронів-камикадзе."
        )
        assert s.kamikaze_drones == 10816

    def test_kamikaze_drones_instrumental_singular_drone(self):
        # msg 27666 — "удар дроном-камікадзе": singular on both nouns.
        s = self._parse("Здійснив 1 691 удар дроном-камікадзе.")
        assert s.kamikaze_drones == 1691

    def test_kamikaze_drones_spaced_dash(self):
        # msg 14986 — "дронами – камікадзе", spaces around the dash.
        s = self._parse("Завдав 1050 ударів дронами – камікадзе.")
        assert s.kamikaze_drones == 1050

    def test_kamikaze_drones_count_separated_by_words(self):
        # The count and the noun are separated by a different word in almost
        # every phrasing; enumerating them is what kept missing new ones.
        for body, expected in [
            ("Ще 51 раз окупанти атакували дронами-камікадзе.", 51),
            ("Зафіксовано 912 ворожих ударів дронами-камікадзе.", 912),
            ("Здійснив більше 1300 атак дронами-камікадзе.", 1300),
            ("Здійснив 1269 уражень дронами-камікадзе.", 1269),
        ]:
            assert self._parse(body).kamikaze_drones == expected, body

    def test_kamikaze_drones_round_figures(self):
        # Through 2024 / early 2025 the drone count was routinely given as a
        # round figure and nothing else. Every one of these is a FLOOR.
        for body, expected in [
            ("Залучив для ураження понад тисячу дронів-камікадзе.", 1000),
            ("Залучили для ураження близько тисячі дронів-камікадзе.", 1000),
            ("Залучили для ураження більше тисячі дронів-камікадзе.", 1000),
            ("Залучив для ураження близько трьох тисяч дронів-камікадзе.", 3000),
            ("Залучив для ураження більш як три тисячі дронів-камікадзе.", 3000),
            ("Залучив для ураження близько півтори тисячі дронів-камікадзе.", 1500),
            ("Задіяли для ураження майже 1,5 тисячі дронів-камікадзе.", 1500),
            ("Задіяли для ударів понад сім сотень дронів-камікадзе.", 700),
            ("Завдав більш як сім сотень ударів дронами-камікадзе.", 700),
            ("Залучили для ураження понад тисячу сто дронів-камікадзе.", 1100),
        ]:
            assert self._parse(body).kamikaze_drones == expected, body

    def test_kamikaze_drones_decimal_is_not_read_as_its_last_digit(self):
        # "1,5 тисячі" — with the multiplier allowed as gap filler the digit
        # branch matches the 5 and stores 1500 as 5. A scale word is excluded
        # from the gap so the phrase reaches the round-figure reader instead.
        assert self._parse(
            "Задіяли для ураження майже 1,5 тисячі дронів-камікадзе."
        ).kamikaze_drones == 1500

    def test_kamikaze_drones_exact_count_wins_over_a_round_one(self):
        # The round-figure reader is a last resort: when the post states an
        # exact number, that is the one stored.
        assert self._parse(
            "Застосував 10 816 дронів-камікадзе, це понад десять тисяч "
            "дронів-камікадзе."
        ).kamikaze_drones == 10816

    def test_kamikaze_drones_gap_does_not_cross_a_sentence(self):
        # The count must be near the noun. Four+ words away — or in the
        # previous sentence — is someone else's number.
        s = self._parse(
            "Ворог застосував 17 ракет. Про застосування ним дронів-камікадзе "
            "не повідомляється."
        )
        assert s.kamikaze_drones is None

    def test_kamikaze_drones_ignores_same_day_block_of_a_wrapup(self):
        # msg 14971 — a "минулої доби" wrap-up that appends a "Від початку
        # цієї доби" block for the day it was POSTED on. The report day's
        # figure is the rounded "понад тисячу"; the same-day block has an
        # exact 51. The exact number is the tempting one and the wrong one.
        text = (
            "Оперативна інформація станом на 08:00 02.05.2026 щодо російського вторгнення\n"
            "Протягом минулої доби зафіксовано 100 бойових зіткнень. "
            "Також противник застосував понад тисячу дронів-камікадзе.\n\n"
            "Від початку цієї доби відбулося 29 бойових зіткнень. "
            "Ще 51 раз окупанти атакували дронами-камікадзе.\n"
            "На Покровському напрямку відбито атаки."
        )
        s = gs.parse_summary(text, _msg(text))
        assert s.kamikaze_drones == 1000

    def test_shellings(self):
        s = self._parse(
            "Загарбники застосували 6000 дронів-камікадзе та здійснили "
            "3379 обстрілів населених пунктів."
        )
        assert s.shellings == 3379

    def test_shellings_singular_nominative(self):
        # msg 38468 — bare "обстріл" for numbers ending in 1 except 11
        s = self._parse(
            "Противник залучив для ураження 5000 дронів-камікадзе та "
            "здійснив 1541 обстріл населених пунктів і позицій."
        )
        assert s.shellings == 1541

    def test_shellings_adjective_between_count_and_noun(self):
        # msg 24444 etc. — "5062 артилерійських обстрілів", 494 posts.
        for body, expected in [
            ("Також ворог здійснив 5062 артилерійських обстрілів.", 5062),
            ("Ворог здійснив 393 артилерійські обстріли.", 393),
            ("Ворог здійснив 5771 артилерійський обстріл.", 5771),
        ]:
            assert self._parse(body).shellings == expected, body

    def test_shellings_given_only_in_thousands(self):
        # 2024 / early 2025 gave the daily total in thousands and nothing
        # else. N × 1000 is a floor, and a floor beats a 100-day hole.
        for body, expected in [
            ("Ворог здійснив понад чотири тисячі обстрілів.", 4000),
            ("Ворог здійснив близько шести тисяч обстрілів.", 6000),
            ("Ворог здійснив понад 3 тисячі обстрілів.", 3000),
            ("Ворог здійснив майже п’ять тисяч обстрілів.", 5000),
        ]:
            assert self._parse(body).shellings == expected, body

    def test_shellings_thousands_with_a_decimal_comma(self):
        # "2,5 тисячі" is 2500. A bare `\d+` matches the "5" and yields 5000.
        assert self._parse(
            "Ворог здійснив понад 2,5 тисячі обстрілів."
        ).shellings == 2500
        assert self._parse(
            "Ворог здійснив близько 4,8 тисяч обстрілів."
        ).shellings == 4800

    def test_shellings_thousands_aggregate_beats_a_later_plain_count(self):
        # msg 19778 — the aggregate is in thousands and an exact per-sector
        # count follows it. Trying plain-then-thousands reads the sector
        # figure; the two forms compete by position instead.
        text = (
            "Оперативна інформація станом на 22:00 01.05.2026 щодо російського вторгнення\n"
            "Від початку цієї доби відбулося 138 бойових зіткнень.\n"
            "Росіяни залучили 847 дронів-камікадзе та здійснили близько "
            "чотирьох тисяч обстрілів.\n"
            "На Покровському напрямку ворог завдав три авіаційні удари, "
            "а також здійснив 313 артилерійських обстрілів."
        )
        assert gs.parse_summary(text, _msg(text)).shellings == 4000

    def test_shellings_not_taken_from_the_kursk_section(self):
        # The sub-section heads "В Курській області" in some reports and
        # "На Курщині" in others; anchoring on only the second spelling let
        # 21 Kursk-sector counts through as daily totals.
        text = (
            "Оперативна інформація станом на 16:00 01.05.2026 щодо російського вторгнення\n"
            "Загалом від початку доби відбулося 53 бойових зіткнення.\n"
            "В Курській області українські оборонці відбили п’ять атак. "
            "Також противник здійснив 89 артилерійських обстрілів.\n"
            "На Покровському напрямку відбито атаки."
        )
        assert gs.parse_summary(text, _msg(text)).shellings is None

    def test_shellings_does_not_match_verb_stem(self):
        # "обстрілювали" / "обстрілювати" share the stem; the negative
        # lookahead keeps the regex from grabbing the count before such a verb.
        s = self._parse(
            "Противник застосував 100 дронів-камікадзе. "
            "Окупанти 5 разів обстрілювали Харків."
        )
        assert s.shellings is None

    def test_shellings_verbal_form(self):
        # msg 42958 (22:00, 2026-11-20) — "N рази обстріляв" instead of
        # "здійснив N обстрілів"; the regular aggregate wording of mid-2024.
        for body, expected in [
            ("Також застосував 4582 дрони-камікадзе та 1562 рази обстріляв "
             "населені пункти й позиції наших військ.", 1562),
            ("Ворог майже 2700 разів обстріляв позиції наших військ і "
             "населені пункти.", 2700),
        ]:
            assert self._parse(body).shellings == expected, body

    def test_shellings_verbal_form_beats_the_mlrs_subcount(self):
        # msg 14750 — the MLRS subset sits on the next line, so the plain
        # branch read 118 as the day's total.
        s = self._parse(
            "Загарбники 4056 разів обстріляли позиції наших військ та мирні "
            "населені пункти із різних видів озброєння, із \n"
            "них 118 обстрілів відбулося з реактивних систем залпового вогню."
        )
        assert s.shellings == 4056

    def test_shellings_verbal_form_rejects_a_regional_tally(self):
        # msg 14761 — a border-region count with no object after the verb.
        s = self._parse(
            "На Чернігівщині та Сумщині станом на зараз загарбники 13 разів "
            "обстріляли з артилерії райони різних населених пунктів."
        )
        assert s.shellings is None

    def test_shellings_rejects_per_direction_kab_line(self):
        # msg 38560 — per-direction sentence with KAB before "31 обстріл"
        # must not be picked up as the global shellings count.
        s = self._parse(
            "Оперативна інформація.\n\n"
            "Від початку доби кількість атак агресора становить 57.\n\n"
            "На Північно-Слобожанському і Курському напрямках ворог завдав "
            "трьох авіаційних ударів, застосувавши дев'ять КАБ, здійснив 31 "
            "обстріл населених пунктів та позицій наших військ."
        )
        assert s.shellings is None

    def test_shellings_rejects_per_direction_inverted_phrasing(self):
        # msg 25890 — per-direction sentence that mentions napramk BEFORE the
        # KAB/shellings pair (sentence flips subject and direction).
        s = self._parse(
            "Оперативна інформація.\n\n"
            "Чотири з п'яти ворожих атак сьогодні відбили українські "
            "захисники на Північно-Слобожанському і Курському напрямках, "
            "на даний час точиться бій. Також противник завдав двох "
            "авіаударів, скинувши при цьому чотири КАБ, здійснив 81 "
            "обстріл, зокрема п'ять – із реактивних систем."
        )
        assert s.shellings is None

    def test_shellings_rejects_kursk_operation_section(self):
        # msg 22276 — the "В операційній зоні на Курщині" sub-section has its
        # own KAB+shellings tally that must not be picked up as the global.
        s = self._parse(
            "Оперативна інформація.\n\n"
            "Загалом від початку доби відбулося 74 бойових зіткнення.\n\n"
            "В операційній зоні на Курщині підрозділи Сил оборони України "
            "відбили чотири атаки. Противник завдав п'ять авіаційних "
            "ударів, скинувши при цьому п'ять КАБ, здійснив понад 181 "
            "обстріл, зокрема п'ять із реактивних систем."
        )
        assert s.shellings is None

    def test_shellings_rejects_mlrs_subset(self):
        # msg 14633 — "51 обстріл з реактивних систем" is the MLRS subset,
        # not the global shellings count (which is missing from this post).
        s = self._parse(
            "Загалом, ворог завдав 6 ракетних та 64 авіаційних удари, "
            "здійснив 51 обстріл з реактивних систем залпового вогню."
        )
        assert s.shellings is None

    def test_shellings_legacy_kab_aggregate(self):
        # msg 15148 — pre-kamikaze form: KAB in same aggregate sentence
        s = self._parse(
            "За уточненою інформацією, за минулу добу ворог завдав 39 "
            "авіаударів із застосуванням 63 КАБів, понад 2500 обстрілів з "
            "різних типів озброєння."
        )
        assert s.shellings == 2500


# ---------------------------------------------------------------------------
# parse_directions
# ---------------------------------------------------------------------------

class TestDirections:
    def test_paired_header_with_ta(self):
        text = _wrap_evening(
            "На Краматорському та Оріхівському напрямках ворог активних дій не проводив."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        labels = {d.direction for d in dirs}
        assert "Kramatorsk" in labels
        assert "Orikhiv" in labels

    def test_paired_header_with_i(self):
        text = _wrap_evening(
            "На Слобожанському і Курському напрямках відбулося три боєзіткнення."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        labels = {d.direction for d in dirs}
        assert "Slobozhanshchyna" in labels
        assert "Kursk" in labels

    def test_en_dash_inside_compound_name(self):
        # msg 38427: "Північно–Слобожанському" uses U+2013 instead of '-'
        text = _wrap_evening(
            "На Північно–Слобожанському і Курському напрямках ворог здійснив 5 атак."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        labels = {d.direction for d in dirs}
        # Both halves of the pair must be present (the en-dash mustn't break the regex).
        assert "Kursk" in labels
        assert any("lobozhansh" in d.direction.lower() for d in dirs)

    def test_stopword_tsomu_filtered(self):
        text = _wrap_evening("На цьому напрямку ворог активних дій не проводив.")
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        assert all(d.direction.lower() != "цьому" for d in dirs)

    def test_stopword_okremykh_filtered(self):
        text = _wrap_evening("На окремих напрямках ситуація стабільна.")
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        assert all(d.direction.lower() != "окремих" for d in dirs)

    def test_main_effort_sentence_total_is_front_wide(self):
        # 06:00 05.05.2023: the "основні зусилля" sentence names the main
        # directions and gives the whole day's total — it handed each of the
        # three 60 (as a shared group) before.
        text = _wrap_evening(
            "Противник зосереджує основні зусилля на веденні наступальних дій на "
            "Лиманському, Бахмутському та Мар’їнському напрямках, де, протягом "
            "доби, підрозділи сил оборони відбили близько 60 атак."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        assert all(d.attacks != 60 for d in dirs)

    def test_continues_attacking_is_not_one_assault(self):
        # 06:00 01.05.2023: "продовжує атакувати позиції" is ongoing pressure
        # with no count, not the single-assault floor of 1.
        text = _wrap_evening(
            "На Лиманському напрямку противник продовжує атакувати позиції сил "
            "оборони. Тривають бої за Мар’їнку."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        lyman = next(d for d in dirs if d.direction == "Lyman")
        assert lyman.attacks is None

    def test_prose_directions_are_not_sectors(self):
        # 2023/24 prose: an Air Force kill "на східному / південному напрямку",
        # "вибули у невідомому напрямку", and a narrative "на Сватівсько-
        # Кремінському напрямку" — none of them a report section.
        text = _wrap_evening(
            "Також на Східному напрямку Повітряні Сили знищили три літаки. "
            "Також на південному напрямку знищено три дрони. "
            "Окупанти викрали КамАЗ та вибули у невідомому напрямку. "
            "Через втрати на Сватівсько-Кремінському напрямку ворог евакуює поранених."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        assert {d.direction for d in dirs} == {"Pokrovsk"}

    def test_attacks_digit(self):
        text = _wrap_evening(
            "На Покровському напрямку з початку доби окупанти 17 разів намагалися потіснити наших воїнів."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        pokrovsk = next(d for d in dirs if d.direction == "Pokrovsk")
        assert pokrovsk.attacks == 17

    def test_attacks_word_form(self):
        text = _wrap_evening(
            "На Лиманському напрямку Сили оборони відбили п'ять боєзіткнень у районах н.п. Дробишеве, Діброва."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        lyman = next(d for d in dirs if d.direction == "Lyman")
        assert lyman.attacks == 5

    def test_ongoing_word_form(self):
        text = _wrap_evening(
            "На Олександрівському напрямку ворог двічі наступав. Одне боєзіткнення триває до цього часу."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        oleks = next(d for d in dirs if d.direction == "Oleksandrivka")
        assert oleks.ongoing == 1

    def test_no_duplicate_emission_for_pair(self):
        # When two paired headers reference the same direction nearby, we
        # should still only emit one row per direction per message.
        text = _wrap_evening(
            "На Краматорському та Оріхівському напрямках ворог активних дій не проводив. "
            "На Краматорському напрямку триває одне боєзіткнення."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        kram = [d for d in dirs if d.direction == "Kramatorsk"]
        assert len(kram) == 1

    def test_comma_separated_triple_header(self):
        # msg 15366: Jun-2024 introduces comma-separated triples —
        # "на Краматорському, Времівському та Оріхівському напрямках".
        # All three must be captured.
        text = _wrap_evening(
            "На Краматорському, Времівському та Оріхівському напрямках "
            "ворог здійснив дві спроби."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        labels = {d.direction for d in dirs}
        assert "Kramatorsk" in labels
        assert "Vremivka" in labels
        assert "Orikhiv" in labels

    def test_no_activity_sentinel_blocks_count_attribution(self):
        # msg 37227: Volyn/Polissia had nothing to report; the next paragraph
        # was a ceasefire-regime cumulative aggregate that mentioned
        # "провів 119 штурмових дій". Without the sentinel guard, both
        # directions got attacks=119, which then tripped the global
        # combat_engagements sanity check and NULL'd a valid value of 107.
        text = _wrap_evening(
            "На Волинському та Поліському напрямках ознак формування "
            "наступальних угруповань ворога не виявлено.\n"
            " \n"
            "Загалом, за час оголошеного режиму припинення вогню… "
            "противник здійснив 1 567 артилерійських обстрілів позицій "
            "наших військ; провів 119 штурмових дій."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        volyn = next(d for d in dirs if d.direction == "Volyn")
        polissia = next(d for d in dirs if d.direction == "Polissia")
        assert volyn.attacks is None
        assert polissia.attacks is None
        assert volyn.ongoing is None
        assert polissia.ongoing is None

    @pytest.mark.parametrize("paragraph, expected", [
        # "рази", and shelling with no attacks at all.
        ("На Північно-Слобожанському напрямку ворог здійснив дві атаки та "
         "44 рази обстріляв позиції наших військ.", 2),
        ("На Північно-Слобожанському напрямку ворог 45 разів обстріляв "
         "позиції наших військ, штурмових дій не було.", None),
        # The same "N разів" with an assault verb is still the attack count.
        ("На Північно-Слобожанському напрямку ворог 14 разів атакував та "
         "159 разів обстріляв позиції наших військ.", 14),
    ])
    def test_times_shelled_is_not_an_attack_count(self, paragraph, expected):
        text = _wrap_evening(paragraph)
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        d = next(d for d in dirs if d.direction == "N-Slobozhanshchyna")
        assert d.attacks == expected

    def test_stopword_lowercase_pivnichnomu_filtered(self):
        # msg 15171: prose "БпЛА...на північному напрямку" refers to the
        # compass direction, not a fighting front. Must not produce a
        # direction row.
        text = _wrap_evening(
            "Противник застосовував чотири безпілотні літальні апарати "
            "на північному напрямку. Два знищено."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        assert all(d.direction.lower() != "північному" for d in dirs)
        assert all(d.direction != "Pivnichnomu" for d in dirs)

    # ── Attack-count patterns added 2026-07 after the 2026-06-23 audit ─────

    def test_attacks_multiword_number(self):
        # Pokrovsk 44: "зупинили сорок чотири атаки" — verb "зупинили"
        # (past pl., previously missing) + compound number "сорок чотири"
        # (previously NUMWORD only accepted a single token).
        text = _wrap_evening(
            "На Покровському напрямку наші захисники зупинили сорок чотири атаки."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        pokrovsk = next(d for d in dirs if d.direction == "Pokrovsk")
        assert pokrovsk.attacks == 44

    def test_attacks_subject_first_word_form(self):
        # Lyman 16: "де окупанти шістнадцять разів атакували" — number
        # precedes the verb, so the leading-verb pattern doesn't fire.
        # Extraction anchors on `разів + attack verb`.
        text = _wrap_evening(
            "На Лиманському напрямку, де окупанти шістнадцять разів "
            "атакували в районах населених пунктів Озерне, Новоселівка."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        lyman = next(d for d in dirs if d.direction == "Lyman")
        assert lyman.attacks == 16

    def test_attacks_subject_first_digit_rasy(self):
        # Huliaipole 24: "24 рази атакували" — same subject-first shape
        # in digit form. "рази" (nom. pl.) previously wasn't in the noun
        # list; only "разів" (gen. pl.) was.
        text = _wrap_evening(
            "На Гуляйпільському напрямку окупанти 24 рази атакували."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        huliai = next(d for d in dirs if d.direction == "Huliaipole")
        assert huliai.attacks == 24

    def test_attacks_verb_provely(self):
        # Kramatorsk 1: "провели одну атаку" — verb "провели" (past pl.)
        # wasn't a prefix of anything in the legacy list.
        text = _wrap_evening(
            "На Краматорському напрямку окупанти провели одну атаку у напрямку Малинівки."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        kram = next(d for d in dirs if d.direction == "Kramatorsk")
        assert kram.attacks == 1

    def test_attacks_bare_shturm_noun(self):
        # Oleksandrivka 1: "здійснили один штурм у бік Х" — bare "штурм"
        # (nom./acc. singular) instead of "штурмових" (adj. genitive plural).
        text = _wrap_evening(
            "На Олександрівському напрямку загарбники здійснили "
            "один штурм у напрямку населеного пункту Олександроград."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        oleks = next(d for d in dirs if d.direction == "Oleksandrivka")
        assert oleks.attacks == 1

    def test_attacks_verb_plural_stems(self):
        # Sanity: the past-plural forms of the pre-existing verbs
        # (`здійснили`, `атакували`, `штурмували`) share only "здійсн"/
        # "атакува"/"штурмува" prefixes with the -ив/-ав masculine forms.
        # The legacy list carried only the -в forms, so plural surface
        # forms silently failed.
        text = _wrap_evening(
            "На Слов'янському напрямку противник здійснили шістнадцять штурмових дій."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        slov = next(d for d in dirs if d.direction == "Sloviansk")
        assert slov.attacks == 16

    def test_attacks_number_precedes_direction(self):
        # 2026-06-30 msg 40587: "Усього 25 атак здійснив ворог на Покровському
        # напрямку." The number sits BEFORE the direction anchor, so the
        # forward-only section slice used to miss it. `count_section`
        # extends backwards to the start of the sentence containing the
        # anchor.
        text = _wrap_evening(
            "Усього 25 атак здійснив ворог на Покровському напрямку. "
            "Окупанти намагалися просунутися у бік Сергіївки."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-06-30")
        pokrovsk = next(d for d in dirs if d.direction == "Pokrovsk")
        assert pokrovsk.attacks == 25

    def test_shelling_count_is_not_read_as_attacks(self):
        # msg 43268 (08:00, 2026-12-24): the direction's paragraph carries its
        # shelling count in the same "N разів" form as an assault count. The
        # position-free digit branch read 159 shellings as 159 attacks, which
        # beat the global 132 bойові зіткнення and got the correct global
        # nulled by the impossibility check. "обстріляв" is shelling, not an
        # assault; the attack count is the word-form "чотири атаки".
        text = _wrap_evening(
            "На Північно-Слобожанському напрямку минулої доби агресор здійснив "
            "чотири атаки, завдав семи авіаударів, скинувши шістнадцять "
            "керованих авіабомб, та 159 разів обстріляв позиції наших військ і "
            "населені пункти."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-12-23")
        ns = next(d for d in dirs if d.direction == "N-Slobozhanshchyna")
        assert ns.attacks == 4

    def test_leading_number_does_not_leak_across_directions(self):
        # Sanity: if a leading-number sentence anchors on X's direction,
        # the NEXT direction Y's backwards-scan must not reach past X's
        # anchor and grab X's number.
        text = _wrap_evening(
            "Усього 10 атак здійснив ворог на Лиманському напрямку. "
            "На Покровському напрямку тривають бойові дії."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-06-30")
        lyman = next(d for d in dirs if d.direction == "Lyman")
        pokrovsk = next(d for d in dirs if d.direction == "Pokrovsk")
        assert lyman.attacks == 10
        assert pokrovsk.attacks is None

    def test_word_form_number_precedes_direction(self):
        # msg 41924 (2026-08-18 22:00): the register the channel adopted
        # ~Jul-2026 for hot sectors leads with a SPELLED-OUT count and puts
        # the verb/subject after — "Шістнадцять атак здійснив ворог на
        # Покровському напрямку." No verb precedes the number, so the
        # verb-anchored word branch misses it; the digit form of this shape
        # was already handled but the word form was not.
        text = _wrap_evening(
            "Шістнадцять атак здійснив ворог на Покровському напрямку. "
            "Чотири боєзіткнення досі тривають."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=41924), "2026-08-18")
        pokrovsk = next(d for d in dirs if d.direction == "Pokrovsk")
        assert pokrovsk.attacks == 16
        assert pokrovsk.ongoing == 4

    def test_word_form_compound_number_precedes_direction(self):
        # msg 41834 (2026-08-11 08:00): compound word-form leading count —
        # "Двадцять п'ять атак здійснив ворог на Покровському напрямку."
        text = _wrap_evening(
            "Двадцять п'ять атак здійснив ворог на Покровському напрямку."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=41834), "2026-08-11")
        pokrovsk = next(d for d in dirs if d.direction == "Pokrovsk")
        assert pokrovsk.attacks == 25

    def test_number_first_subject_zafiksovano(self):
        # msg 41832 (2026-08-10 22:00): "Сім атак окупантів зафіксовано на
        # Гуляйпільському напрямку …" — number first, subject "окупантів",
        # verb "зафіксовано" last. No leading verb anchor.
        text = _wrap_evening(
            "Сім атак окупантів зафіксовано на Гуляйпільському напрямку "
            "в районах населених пунктів Воздвижівка, Рівне."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=41832), "2026-08-10")
        huliai = next(d for d in dirs if d.direction == "Huliaipole")
        assert huliai.attacks == 7

    def test_number_first_sproby_prosunutysia(self):
        # msg 41924 (2026-08-18 22:00): "Дві спроби загарбників просунутися
        # відбивали на Лиманському напрямку …" — count leads, verb trails.
        text = _wrap_evening(
            "Дві спроби загарбників просунутися відбивали на Лиманському "
            "напрямку у бік населеного пункту Лиман."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=41924), "2026-08-18")
        lyman = next(d for d in dirs if d.direction == "Lyman")
        assert lyman.attacks == 2

    def test_adjective_between_number_and_noun_digit(self):
        # msg 41924 (2026-08-18 22:00): "відбивали 12 ворожих штурмів" —
        # the "ворожих" adjective sits between the digit and the noun.
        text = _wrap_evening(
            "На Костянтинівському напрямку Сили оборони відбивали 12 ворожих "
            "штурмів у районах населених пунктів Костянтинівка, Новоселівка. "
            "Одне боєзіткнення триває."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=41924), "2026-08-18")
        kost = next(d for d in dirs if d.direction == "Kostiantynivka")
        assert kost.attacks == 12
        assert kost.ongoing == 1

    def test_adjective_between_number_and_noun_word(self):
        # msg 41834 (2026-08-11 08:00): word-form count with intervening
        # adjective — "зупинили чотири ворожі штурми" (paired Kursk /
        # N-Slobozhanshchyna). NUMWORD must not swallow "ворожі".
        text = _wrap_evening(
            "На Північно-Слобожанському і Курському напрямках минулої доби "
            "наші захисники зупинили чотири ворожі штурми."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=41834), "2026-08-11")
        by = {d.direction: d for d in dirs}
        assert by["Kursk"].attacks == 4
        assert by["N-Slobozhanshchyna"].attacks == 4

    def test_nastupalni_dii_noun(self):
        # msg 41915 (2026-08-18 08:00): "здійснили п'ять наступальних дій" —
        # "наступальн(і/их/у) дії" as the action noun.
        text = _wrap_evening(
            "На Краматорському напрямку російські загарбники здійснили "
            "п'ять наступальних дій в районі Міньківки та в бік Юрківки."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=41915), "2026-08-18")
        kram = next(d for d in dirs if d.direction == "Kramatorsk")
        assert kram.attacks == 5

    def test_dvichi_atakuvaly(self):
        # msg 41864 (2026-08-13 08:00): "окупанти двічі атакували …" —
        # adverbial word-number ("двічі" = 2) directly before the verb.
        text = _wrap_evening(
            "На Краматорському напрямку окупанти двічі атакували у районі "
            "Федорівки Другої та в бік Юрківки."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=41864), "2026-08-13")
        kram = next(d for d in dirs if d.direction == "Kramatorsk")
        assert kram.attacks == 2

    def test_singular_raz_attack_verb(self):
        # msg 41834-era: singular "раз" (no -ів/-и suffix) before an attack
        # verb — "окупанти 21 раз атакували" / "21 раз намагалися потіснити".
        text = _wrap_evening(
            "На Гуляйпільському напрямку окупанти 21 раз атакували."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-08-11")
        huliai = next(d for d in dirs if d.direction == "Huliaipole")
        assert huliai.attacks == 21

    def test_singular_raz_does_not_overmatch_razu(self):
        # "разу" (once, gen.) must NOT be read as a count — there is no verb
        # across a space after "раз" in "жодного разу".
        text = _wrap_evening(
            "На Сумському напрямку ворог жодного разу не атакував позиції."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-08-11")
        sumy = next((d for d in dirs if d.direction == "Sumy"), None)
        assert sumy is not None
        assert sumy.attacks is None

    def test_adverbial_number_before_attempt_verb(self):
        # "ворог двічі намагався просунутися" / "тричі намагалися прорвати
        # оборону" — adverbial word-number before намага/наступа, no "раз"
        # and no attack noun.
        text = _wrap_evening(
            "На Олександрівському напрямку ворог тричі намагався просунутися "
            "у районі населеного пункту Толстой."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-08-11")
        olek = next(d for d in dirs if d.direction == "Oleksandrivka")
        assert olek.attacks == 3

    def test_total_preferred_over_repelled_subset(self):
        # msg 16687: the narrative style states a TOTAL of enemy assaults and
        # the repelled subset in one paragraph — "агресор шість разів штурмував
        # … зупинили чотири ворожих атаки, ще дві триває" (6 = 4 repelled + 2
        # ongoing). The attack count is the total 6, not the repelled 4. The
        # "N разів <verb>" total on the anchor sentence overrides the repelled
        # form the adjective branch would otherwise capture.
        text = _wrap_evening(
            "На Времівському напрямку за сьогодні агресор шість разів штурмував "
            "передній край оборони в напрямку Водяного та Вугледару. Українські "
            "воїни зупинили чотири ворожих атаки, ще дві атаки триває."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=16687), "2025-01-01")
        vrem = next(d for d in dirs if d.direction == "Vremivka")
        assert vrem.attacks == 6

    def test_total_in_later_sentence_zagalom(self):
        # msg 25320: the report leads with the repelled subset and closes with
        # an explicit "Загалом" total a sentence later — "…зупинили п'ять
        # ворожих атак на Торецькому напрямку. Загалом ворог десять разів
        # намагався…". The total 10 wins over the repelled 5; the "Загалом"
        # marker makes it safe to look past the anchor sentence.
        text = _wrap_evening(
            "Сили оборони вже успішно зупинили п'ять ворожих атак на Торецькому "
            "напрямку. Загалом ворог десять разів намагався вклинитися в нашу "
            "оборону в районах Щербинівки та Диліївки."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=25320), "2025-06-15")
        tor = next(d for d in dirs if d.direction == "Toretsk")
        assert tor.attacks == 10

    def test_zagalom_total_does_not_catch_global_aggregate(self):
        # Guard: the global daily aggregate also opens with "Загалом" but counts
        # "боєзіткнень", not "разів <verb>" — a direction with no per-direction
        # total must not absorb it.
        text = _wrap_evening(
            "На Придніпровському напрямку ворог наступальних дій не проводив."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        prydn = next(d for d in dirs if d.direction == "Prydniprovske")
        assert prydn.attacks is None

    def test_total_override_does_not_bleed_next_direction(self):
        # Guard: the total override is bounded to the anchor's own sentence, so
        # a NEXT direction's "N разів намагався … на X напрямку" total (a
        # separate sentence, which becomes its own anchor) must not bleed back.
        # msg 25196: Toretsk reports "провів 12 наступальних дій"; the following
        # "ворог 56 разів намагався … на Покровському напрямку" belongs to
        # Pokrovsk. Toretsk must stay 12.
        text = _wrap_evening(
            "На Торецькому напрямку ворог провів 12 наступальних дій у районах "
            "Диліївки та Торецька, два боєзіткнення триває. "
            "Від початку доби ворог 56 разів намагався вклинитися в нашу оборону "
            "на Покровському напрямку в районах Мирного та Лисівки."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=25196), "2025-06-06")
        by = {d.direction: d for d in dirs}
        assert by["Toretsk"].attacks == 12
        assert by["Pokrovsk"].attacks == 56

    def test_missing_period_does_not_bleed_previous_direction(self):
        # msg 33053: the previous direction's sentence has no terminating
        # period, so the backward count-window would otherwise reach back into
        # it — "…зупинили 13 ворожих атак [no period] На Гуляйпільському
        # напрямку … зупинили 21 спробу". Huliaipole must read its own 21, not
        # the neighbour's 13. Capping the backward reach when no sentence
        # boundary exists prevents the bleed.
        text = _wrap_evening(
            "На Олександрівському напрямку українські підрозділи зупинили 13 "
            "ворожих атак поблизу Зеленого Гаю, ще три боєзіткнення "
            "залишаються незавершені\n\n"
            "На Гуляйпільському напрямку наші оборонці зупинили 21 спробу "
            "ворога просунутись уперед в районах Варварівки та Гуляйполя."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=33053), "2025-11-01")
        by = {d.direction: d for d in dirs}
        assert by["Oleksandrivka"].attacks == 13
        assert by["Huliaipole"].attacks == 21

    def test_number_first_does_not_bleed_neighbour_ongoing(self):
        # msg 35620: the paired "Північно-Слобожанському і Курському" sentence
        # only reports air/shelling metrics (no ground assaults → attacks None).
        # The FOLLOWING direction is written "На Південно-Слобожанському наразі
        # триває одна атака ворога в напрямку …" — word order the anchor regex
        # doesn't catch, so it isn't its own anchor and its "одна атака" used to
        # bleed backwards into Kursk via the permissive number-first fallback.
        # Bounding that fallback to the anchor's own sentence must keep Kursk None.
        text = _wrap_evening(
            "На Північно-Слобожанському і Курському напрямках ворог завдав "
            "одного авіаудару, скинув три авіабомби, здійснив 90 обстрілів "
            "позицій наших військ. "
            "На Південно-Слобожанському наразі триває одна атака ворога в "
            "напрямку населеного пункту Стариця."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=35620), "2026-03-03")
        by = {d.direction: d for d in dirs}
        assert by["Kursk"].attacks is None
        assert by["N-Slobozhanshchyna"].attacks is None

    def test_word_form_ongoing_only_not_counted_as_attack(self):
        # Guard: an ongoing-only paragraph (no attack count) must stay None —
        # the negative lookahead on the number-first fallback rejects the
        # trailing "…боєзіткнення триває" clause.
        text = _wrap_evening(
            "На Лиманському напрямку ворог намагався просунутися. "
            "Одне боєзіткнення триває."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-08-18")
        lyman = next(d for d in dirs if d.direction == "Lyman")
        assert lyman.attacks is None
        assert lyman.ongoing == 1

    def test_paired_anchor_marks_group_size_and_id(self):
        # "На X і Y напрямках N ..." is grammatically a plural summary — N is
        # a total for the pair, not per each. Parser records that via
        # `attacks_group_size = 2` and a shared `attacks_group_id` on both
        # rows; solo entries in the same report stay at size=1, id=NULL.
        text = _wrap_evening(
            "На Північно-Слобожанському і Курському напрямках "
            "відбулося девʼять боєзіткнень. "
            "На Покровському напрямку ворог здійснив сорок чотири атаки."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-06-23")
        by_dir = {d.direction: d for d in dirs}

        # Paired: both rows carry the same N (unchanged raw value), size=2,
        # and the same non-null group_id.
        assert by_dir["N-Slobozhanshchyna"].attacks == 9
        assert by_dir["Kursk"].attacks == 9
        assert by_dir["N-Slobozhanshchyna"].attacks_group_size == 2
        assert by_dir["Kursk"].attacks_group_size == 2
        assert by_dir["N-Slobozhanshchyna"].attacks_group_id is not None
        assert by_dir["N-Slobozhanshchyna"].attacks_group_id == by_dir["Kursk"].attacks_group_id

        # Solo: group_size=1, group_id=None.
        assert by_dir["Pokrovsk"].attacks == 44
        assert by_dir["Pokrovsk"].attacks_group_size == 1
        assert by_dir["Pokrovsk"].attacks_group_id is None

    def test_triple_paired_anchor_group_size_3(self):
        # "На X, Y та Z напрямках" — three-way group.
        text = _wrap_evening(
            "На Краматорському, Времівському та Оріхівському напрямках "
            "ворог здійснив дві спроби."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        for name in ("Kramatorsk", "Vremivka", "Orikhiv"):
            d = next(x for x in dirs if x.direction == name)
            assert d.attacks_group_size == 3, name
            assert d.attacks_group_id is not None, name
        # All three share the same group_id.
        ids = {next(x for x in dirs if x.direction == n).attacks_group_id
               for n in ("Kramatorsk", "Vremivka", "Orikhiv")}
        assert len(ids) == 1

    def test_no_activity_sturmovyh_dii(self):
        # "штурмових дій не проводив" — variant of the no-activity
        # sentinel not covered by the legacy "активних дій не проводив".
        text = _wrap_evening(
            "На Оріхівському та Придніпровському напрямках минулої доби "
            "ворог штурмових дій не проводив."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        orikh = next(d for d in dirs if d.direction == "Orikhiv")
        prydn = next(d for d in dirs if d.direction == "Prydniprovske")
        assert orikh.attacks is None
        assert prydn.attacks is None

    # --- word-form counts the anchored branches miss -----------------------
    # All four shapes below stored NULL before 2026-09: the position-free
    # branch at the top of the chain only handles DIGITS, and every word-form
    # branch is anchored to a verb or noun on one specific side of the number.

    def test_futility_adjective_between_number_and_noun(self):
        # msg 39778 (2026-06-10): "здійснив одну марну спробу" — the adjective
        # splits number from noun, so the adjacency-based branches miss it.
        text = _wrap_evening(
            "На Придніпровському напрямку противник здійснив одну марну "
            "спробу прорвати нашу оборону в районі острова Білогрудий."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-06-10")
        assert next(d for d in dirs if d.direction == "Prydniprovske").attacks == 1

    def test_futility_adjective_plural(self):
        # msg 24949 (2025-05-30): "провів чотири безрезультатні атаки".
        text = _wrap_evening(
            "На Придніпровському напрямку ворог провів чотири безрезультатні "
            "атаки, окрім того, некерованими авіаракетами вдарив по Миколаївці."
        )
        dirs = gs.parse_directions(text, _msg(text), "2025-05-30")
        assert next(d for d in dirs if d.direction == "Prydniprovske").attacks == 4

    def test_adverbial_number_after_verb(self):
        # msg 42050 (2026-08-27): "противник атакував двічі" — the count
        # FOLLOWS the verb and carries no noun, so nothing anchored matches.
        text = _wrap_evening(
            "На Північно-Слобожанському та Курському напрямках від початку "
            "доби противник атакував двічі, здійснив 40 обстрілів позицій "
            "наших військ і населених пунктів."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=42050), "2026-08-27")
        assert next(d for d in dirs if d.direction == "Kursk").attacks == 2

    def test_adverbial_number_before_conducting_verb(self):
        # msg 42133 (2026-09-05): "двічі проводив штурмові дії" — `проводив`
        # sits between the number and the noun.
        text = _wrap_evening(
            "На Олександрівському напрямку ворог двічі проводив штурмові "
            "дії в бік Тернового та Зеленого Гаю."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=42133), "2026-09-05")
        assert next(d for d in dirs if d.direction == "Oleksandrivka").attacks == 2

    def test_adverbial_number_not_taken_from_a_strike_clause(self):
        # The adverbial branch is position-free, so it is gated on the anchor
        # sentence being about assaults at all. A "двічі" attached to an
        # air-strike clause must NOT become an attack count.
        text = _wrap_evening(
            "На Оріхівському напрямку противник двічі завдав авіаційних "
            "ударів, скинувши чотири керовані авіабомби."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        assert next(d for d in dirs if d.direction == "Orikhiv").attacks is None

    def test_word_number_plus_raz_after_verb(self):
        # msg 42075 (2026-08-30): "намагався покращити свої позиції один раз".
        text = _wrap_evening(
            "На Придніпровському напрямку ворог намагався покращити свої "
            "позиції один раз."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=42075), "2026-08-30")
        assert next(d for d in dirs if d.direction == "Prydniprovske").attacks == 1

    def test_word_number_plus_raz_with_unlisted_verb(self):
        # msg 39397 (2026-06-01): "один раз йшли в атаку" — `йшли` is in none
        # of the verb lists, so only a position-free read catches it.
        text = _wrap_evening(
            "На Куп’янському напрямку окупанти один раз йшли в атаку, "
            "намагаючись витіснити наші підрозділи поблизу Курилівки."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=39397), "2026-06-01")
        assert next(d for d in dirs if d.direction == "Kupiansk").attacks == 1

    def test_genitive_razu_is_not_a_count(self):
        # "разу" (gen. sg.) must not be read as "раз" + a number.
        text = _wrap_evening(
            "На Оріхівському напрямку жодного разу ворог не атакував."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        assert next(d for d in dirs if d.direction == "Orikhiv").attacks is None

    # --- unnumbered singular assault → 1 -----------------------------------

    def test_singular_assault_verb_plus_target_clause(self):
        # msg 42131 (2026-09-05): "штурмували в бік Юрківки" — one assault,
        # written without a numeral.
        text = _wrap_evening(
            "На Краматорському напрямку російські загарбники штурмували "
            "в бік Юрківки."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=42131), "2026-09-05")
        assert next(d for d in dirs if d.direction == "Kramatorsk").attacks == 1

    def test_singular_assault_repelled_attempt(self):
        # msg 42133 (2026-09-05): "зупинили спробу противника просунутися".
        text = _wrap_evening(
            "На Оріхівському напрямку наші захисники зупинили спробу "
            "противника просунутися вперед у районі Павлівки."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=42133), "2026-09-05")
        assert next(d for d in dirs if d.direction == "Orikhiv").attacks == 1

    def test_singular_assault_accusative_object(self):
        # msg 41924 (2026-08-18): "ворог здійснив атаку у бік …".
        text = _wrap_evening(
            "На Олександрівському напрямку ворог здійснив атаку у бік "
            "Нового Запоріжжя."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=41924), "2026-08-18")
        assert next(d for d in dirs if d.direction == "Oleksandrivka").attacks == 1

    def test_singular_assault_plural_noun_not_matched(self):
        # Only singular accusative objects count as one assault. An unnumbered
        # PLURAL ("відбили атаки") says nothing about how many, so it stays NULL.
        text = _wrap_evening(
            "На Оріхівському напрямку наші захисники відбили атаки противника."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        assert next(d for d in dirs if d.direction == "Orikhiv").attacks is None

    def test_singular_assault_negated_verb_not_matched(self):
        # msg 42131 (2026-09-05): "атакувальних дій не проводили" — a negation
        # the no-activity sentinel doesn't cover; the `(?<!не )` guard must
        # keep the singular branch from reading it as one assault.
        text = _wrap_evening(
            "На Придніпровському напрямку окупанти атакувальних дій не проводили."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=42131), "2026-09-05")
        assert next(d for d in dirs if d.direction == "Prydniprovske").attacks is None

    def test_numbered_count_wins_over_singular_fallback(self):
        # The singular fallback runs last: an explicit count must survive it.
        text = _wrap_evening(
            "На Краматорському напрямку Сили оборони відбили 12 ворожих "
            "штурмів, ворог штурмував в бік Юрківки."
        )
        dirs = gs.parse_directions(text, _msg(text), "2026-05-01")
        assert next(d for d in dirs if d.direction == "Kramatorsk").attacks == 12


    # --- digit counts the anchored branches miss ---------------------------
    # Same four shapes as the word forms above. The primary digit branch is
    # position-free but insists the number sit directly against the noun, with
    # only a hardcoded "ворож…" allowed in between.

    def test_digit_with_singular_raz(self):
        # msg 35056 (2026-02-15) / the Lyman series: Ukrainian takes the
        # SINGULAR "раз" after a number ending in 1, so "21 раз" / "31 раз" /
        # "41 раз" were the only counts the `раз(ів|и)` branch could not see —
        # which is exactly why 21, 31 and 41 were the values missing from the
        # corpus.
        text = _wrap_evening(
            "На Олександрівському напрямку противник атакував 21 раз."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=35056), "2026-02-15")
        assert next(d for d in dirs if d.direction == "Oleksandrivka").attacks == 21

    def test_digit_with_adjective_before_the_noun(self):
        # msg 14648 (2024-05-14): "6 безуспішних штурмових дій".
        text = _wrap_evening(
            "На Времівському напрямку зафіксовано 6 безуспішних штурмових дій "
            "ворога біля Старомайорського."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=14648), "2024-05-14")
        assert next(d for d in dirs if d.direction == "Vremivka").attacks == 6

    def test_digit_survives_a_mistyped_adjective(self):
        # msg 38334 (2026-05-07): "17 вороєих атак" — the channel's typo for
        # "ворожих". The old branch hardcoded that one adjective, so a single
        # wrong letter dropped the count; the slot is now any single word.
        text = _wrap_evening(
            "На Гуляйпільському напрямку відбулося 17 вороєих атак у районах "
            "населених пунктів Рибне та Добропілля."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=38334), "2026-05-07")
        assert next(d for d in dirs if d.direction == "Huliaipole").attacks == 17

    def test_adjective_slot_does_not_eat_the_noun(self):
        # "Чотири невдалих спроби штурмувати" — the noun slot must not match
        # the VERB "штурмувати", or the two-token word-number swallows "Чотири
        # невдалих", the real noun fills the adjective slot, and the count is
        # lost to a failed conversion.
        text = _wrap_evening(
            "Чотири невдалих спроби штурмувати позиції українських воїнів було "
            "здійснено агресором на Придніпровському напрямку."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=16460), "2024-08-02")
        assert next(d for d in dirs if d.direction == "Prydniprovske").attacks == 4

    def test_prose_matching_the_shape_does_not_hide_the_real_count(self):
        # msg 18239 (2024-10-27): "не полишає спроб вибити" fits <word> <word>
        # <noun> without containing a number, and it comes BEFORE the actual
        # count. A match that doesn't convert isn't evidence there's no count.
        text = _wrap_evening(
            "На Придніпровському напрямку противник не полишає спроб вибити "
            "наші підрозділи із займаних позицій, де протягом доби було "
            "здійснено три невдалі штурми позицій українських воїнів."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=18239), "2024-10-27")
        assert next(d for d in dirs if d.direction == "Prydniprovske").attacks == 3

    def test_running_total_register(self):
        # The 2024 register: the report states how the count MOVED rather than
        # what it is — "кількість ворожих атак зросла до 33" (msg 14633).
        text = _wrap_evening(
            "На Покровському напрямку кількість ворожих атак зросла до 33."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=14633), "2024-05-13")
        assert next(d for d in dirs if d.direction == "Pokrovsk").attacks == 33

    def test_running_total_register_word_form(self):
        # msg 14910: "наростили кількість штурмових дій до семи".
        text = _wrap_evening(
            "На Краматорському напрямку окупанти наростили кількість штурмових "
            "дій до семи."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=14910), "2024-05-25")
        assert next(d for d in dirs if d.direction == "Kramatorsk").attacks == 7

    # --- anchor-sentence bounds --------------------------------------------

    def test_missing_period_does_not_import_the_next_directions_count(self):
        # msg 40380 (2026-06-24): upstream dropped the terminating period, so
        # the anchor's "own sentence" ran into the next direction's clause and
        # gave Oleksandrivka a 4 on a day it wasn't attacked at all.
        text = _wrap_evening(
            "На Олександрівському напрямку наступальних дій ворога на цей час "
            "не зафіксовано\n"
            "На Гуляйпільському напрямку Сили оборони відбивали чотири ворожих "
            "атаки у бік населених пунктів Гірке та Чарівне."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=40380), "2026-06-24")
        assert next(d for d in dirs if d.direction == "Oleksandrivka").attacks is None
        assert next(d for d in dirs if d.direction == "Huliaipole").attacks == 4

    def test_stop_word_anchor_does_not_cut_the_sentence_short(self):
        # msg 34202 (2026-01-25): "загалом на даному напрямку відбулось чотири
        # боєзіткнення" is a second clause about the CURRENT direction. The
        # bound above must step over it — "даному" is a stop word, not a
        # neighbouring direction.
        text = _wrap_evening(
            "На Куп’янському напрямку ворог намагається наступати у бік "
            "Піщаного та Петропавлівки, загалом на даному напрямку відбулось "
            "чотири боєзіткнення, одне з яких наразі триває."
        )
        dirs = gs.parse_directions(text, _msg(text, mid=34202), "2026-01-25")
        assert next(d for d in dirs if d.direction == "Kupiansk").attacks == 4


# ---------------------------------------------------------------------------
# Narrative mentions — an anchor buried in prose is not the direction's report
# ---------------------------------------------------------------------------

class TestNarrativeMentions:
    def _dirs(self, body, mid=14661, date="2024-05-14"):
        text = _wrap_evening(body)
        return {d.direction: d for d in gs.parse_directions(text, _msg(text, mid=mid), date)}

    def test_instrumental_attack_count(self):
        # msg 15229 / 17121: the attack count in the instrumental case, which
        # UA_NUM didn't know, so both directions stored NULL (Siversk had no row).
        d = self._dirs(
            "На Краматорському напрямку активність російських загарбників "
            "обмежилась п'ятьма бойовими зіткненнями.\n"
            "Активність ворога на Сіверському напрямку проявилась сімома штурмовими діями.",
            mid=15229, date="2024-06-06",
        )
        assert d["Kramatorsk"].attacks == 5
        assert d["Siversk"].attacks == 7

    def test_lead_mention_does_not_lock_out_the_real_paragraph(self):
        # msg 14661: the opener names two sectors, the real figures come later.
        # The first anchor per direction wins, so the mention wasn't just adding
        # a bad row — it was taking the slot. Both used to read 145, the whole
        # front's total.
        d = self._dirs(
            "Сьогодні ворог концентрував свої зусилля у Харківській області, "
            "а також на Краматорському та Покровському напрямках.\n"
            "На Краматорському напрямку підрозділи наших військ відбили 12 атак.\n"
            "На Покровському напрямку наші підрозділи відбили 33 атаки противника."
        )
        assert d["Kramatorsk"].attacks == 12
        assert d["Pokrovsk"].attacks == 33
        # …and as their own reports, not as a shared pair total.
        assert d["Kramatorsk"].attacks_group_size == 1

    def test_mention_with_nothing_of_its_own_emits_no_row(self):
        # msg 14659: one passing mention, no count anywhere for it. A row here
        # could only hold a number borrowed from a neighbour.
        d = self._dirs(
            "Високою інтенсивність бойових дій залишається і на Сіверському "
            "напрямку.\n"
            "На Лиманському напрямку ворог здійснив 16 атак.",
            mid=14659,
        )
        assert "Siversk" not in d
        assert d["Lyman"].attacks == 16

    def test_front_wide_sentence_does_not_donate_its_figure(self):
        # msg 15068: the figure is the whole front's and the sentence says the
        # sectors hold half of it, yet both rows took all 84.
        d = self._dirs(
            "Від початку доби на фронтах російсько-української війни відбулося "
            "84 бойові зіткнення, із них половина – на Курахівському та "
            "Покровському напрямках.\n"
            "На Покровському напрямку ворог здійснив 21 спробу прорвати рубежі.",
            mid=15068, date="2024-05-30",
        )
        assert "Kurakhove" not in d
        assert d["Pokrovsk"].attacks == 21

    def test_partitive_marker_blocks_the_figure(self):
        # msg 14714: "…44 бойові зіткнення, найбільше – на X, Y і Z напрямках"
        # named three sectors as holding the largest share and gave each all 44.
        d = self._dirs(
            "З початку поточної доби відбулося вже 44 бойові зіткнення, "
            "найбільше – на Сіверському, Краматорському і Курахівському "
            "напрямках.",
            mid=14714, date="2024-05-18",
        )
        assert not ({"Siversk", "Kramatorsk", "Kurakhove"} & set(d))

    def test_inverted_register_still_reads_its_own_count(self):
        # The count-first shape is mid-sentence too, but the figure is right
        # there in the anchor's own sentence — it must keep working.
        d = self._dirs("Усього 38 атак відбито на Покровському напрямку.")
        assert d["Pokrovsk"].attacks == 38

    def test_mid_sentence_line_with_its_own_count_still_reads(self):
        d = self._dirs(
            "Крім того, на Харківському напрямку росіяни здійснили шість "
            "безуспішних атак поблизу Глибокого."
        )
        assert d["Kharkiv"].attacks == 6

    def test_mid_sentence_no_activity_mention_keeps_its_row(self):
        # msg 40564: this IS the direction's report, and NULL is the right
        # answer rather than a missing one.
        d = self._dirs(
            "Сьогодні ворог не проявляв активності на Краматорському, "
            "Олександрівському та Придніпровському напрямках.",
            mid=40564, date="2026-06-29",
        )
        assert d["Kramatorsk"].attacks is None
        assert "Oleksandrivka" in d and "Prydniprovske" in d

    def test_backward_reach_stops_at_the_line_break(self):
        # msg 14669: the header has no closing period, so the search for the
        # previous sentence end landed inside "станом на 16.30 15.05.2024" and
        # its digits made the mention look like it had a count of its own —
        # which kept it from being skipped, and locked out the real 25.
        d = self._dirs(
            "Оперативна інформація станом на 16.30 15.05.2024 щодо російського "
            "вторгнення\n"
            "Окупанти й надалі концентрують найбільші зусилля на Куп’янському "
            "та Покровському напрямках.\n"
            "На Куп’янському напрямку ворог 25 разів атакував в районах "
            "Стельмахівки та Синьківки.",
            mid=14669, date="2024-05-15",
        )
        assert d["Kupiansk"].attacks == 25


# ---------------------------------------------------------------------------
# "N of M" — one sentence carrying both the total and the part still running
# ---------------------------------------------------------------------------

class TestOfConstructions:
    def _dir(self, body, name, mid=15376, date="2024-06-12"):
        text = _wrap_evening(body)
        dirs = gs.parse_directions(text, _msg(text, mid=mid), date)
        return next(d for d in dirs if d.direction == name)

    def test_total_first(self):
        # msg 15376 (2024-06-12): "З 31 атаки ворога 12 іще тривають" — the
        # ongoing regex read the number nearest the front and stored 31 as both
        # the total AND the ongoing count.
        d = self._dir(
            "Досі найгарячіше на Покровському напрямку. З 31 атаки ворога 12 "
            "іще тривають.",
            "Pokrovsk",
        )
        assert (d.attacks, d.ongoing) == (31, 12)

    def test_ongoing_first(self):
        # msg 35367: "Дві з трьох атак тривають" — same two figures, opposite
        # order, and the preposition is what tells them apart.
        d = self._dir(
            "На Слов’янському напрямку окупанти намагалися просунутися у бік "
            "Ямполя. Дві з трьох атак тривають.",
            "Sloviansk", mid=35367, date="2026-02-24",
        )
        assert (d.attacks, d.ongoing) == (3, 2)

    def test_leading_figure_is_the_repelled_part_when_a_repel_verb_follows(self):
        # msg 29107: "П’ять із шести атак ВІДБИЛИ …, триває ще одне
        # боєзіткнення" — five repelled of six, one still running. Reading the
        # leading figure as ongoing would give 5.
        d = self._dir(
            "На Куп’янському напрямку агресор проводив наступальні дії в бік "
            "Куп’янська. П’ять із шести атак відбили українські воїни, триває "
            "ще одне бойове зіткнення.",
            "Kupiansk", mid=29107, date="2025-09-17",
        )
        assert (d.attacks, d.ongoing) == (6, 1)

    def test_repelled_shape_without_a_figure_does_not_infer_the_remainder(self):
        # msg 19383: "Дві з восьми атак … відбито – тривають бої" states that
        # fighting continues but never says how much of it. The total is a
        # fact; six would be an inference.
        d = self._dir(
            "На Сіверському напрямку ворог атакує райони населених пунктів "
            "Білогорівка та Сіверськ. Дві з восьми атак супротивника відбито "
            "– тривають бої.",
            "Siversk", mid=19383, date="2024-12-17",
        )
        assert (d.attacks, d.ongoing) == (8, None)

    def test_of_these_gives_the_ongoing_without_a_total(self):
        # msg 37563: "Одна з цих атак – триває" — the total is a back-reference
        # to the count already stated, so only `ongoing` comes from it.
        d = self._dir(
            "На Краматорському напрямку окупанти шість разів атакували в бік "
            "Никифорівки. Одна з цих атак – триває.",
            "Kramatorsk", mid=37563, date="2026-04-21",
        )
        assert (d.attacks, d.ongoing) == (6, 1)

    def test_of_these_with_the_verb_first(self):
        # msg 15447: "Наразі тривають дев’ять з них" — same back-reference, the
        # other word order. It had been reading a neighbour's 3.
        d = self._dir(
            "На Покровському напрямку 29 разів за сьогодні відбувалися "
            "боєзіткнення різної інтенсивності. Наразі тривають дев’ять з них, "
            "а саме в районах Сокола та Невельського.",
            "Pokrovsk", mid=15447, date="2024-06-15",
        )
        assert (d.attacks, d.ongoing) == (29, 9)

    def test_paragraphs_own_closing_sentence_survives_a_missing_period(self):
        # msg 25063: "Чотири боєзіткнення досі тривають" ends the paragraph
        # with no full stop. The forward window is cut at the LINE break for
        # exactly this reason — cutting at the last period would drop it.
        d = self._dir(
            "На Куп’янському напрямку ворог п’ять разів атакував у районах "
            "Піщаного та Зеленого Гаю. Чотири боєзіткнення досі тривають\n"
            "На Лиманському напрямку за день загарбницька армія здійснила "
            "десять атак.",
            "Kupiansk", mid=25063, date="2025-06-02",
        )
        assert (d.attacks, d.ongoing) == (5, 4)

    def test_a_word_is_not_a_figure(self):
        # The slots sit at a lazy distance from their anchor, so a permissive
        # token grabs the first word it reaches — "З 31 атаки ВОРОГА 12 іще
        # тривають" captured "ворога" as the ongoing count.
        assert gs._of_construction("З 31 атаки ворога 12 іще тривають.") == (31, 12)

    def test_previous_directions_dangling_clause_does_not_carry_over(self):
        # msg 41976: Lyman's paragraph ends "Одна з цих атак - триває" with no
        # full stop, so a window that reaches backwards would hand that 1 to
        # Sloviansk.
        d = self._dir(
            "На Лиманському напрямку ворог атакував у бік Лиману. "
            "Одна з цих атак - триває\n"
            "На Слов’янському напрямку Сили оборони зупинили вісім спроб "
            "загарбників йти вперед у районі Кривої Луки. Триває бій.",
            "Sloviansk", mid=41976, date="2026-08-21",
        )
        assert (d.attacks, d.ongoing) == (8, None)

    def test_inverted_word_order_belongs_to_its_own_direction(self):
        # msg 15006: "10 з 25 боїв ще тривають на Покровському напрямку" puts
        # the figures BEFORE the direction, so a window running forward to the
        # next anchor would leave them with the previous one — Kramatorsk came
        # out with six attacks and ten of them ongoing.
        body = (
            "На Краматорському напрямку від початку доби противник шість разів "
            "намагався покращити своє тактичне положення. По Дружківці "
            "терористи скинули одну КАБ.\n"
            "10 з 25 боїв ще тривають на Покровському напрямку."
        )
        kram = self._dir(body, "Kramatorsk", mid=15006, date="2024-05-28")
        assert (kram.attacks, kram.ongoing) == (6, None)


# ---------------------------------------------------------------------------
# "respectively" anchors — one figure PER direction, not one shared total
# ---------------------------------------------------------------------------

class TestRespectiveCounts:
    def _dirs(self, sentence, mid=15376, date="2024-06-12"):
        text = _wrap_evening(sentence)
        return {d.direction: d for d in gs.parse_directions(text, _msg(text, mid=mid), date)}

    def test_splits_the_figures_across_the_named_directions(self):
        # msg 15376 (2024-06-12), the only instance in the corpus: "зросла до
        # 13 і восьми відповідно" is 13 for Siversk and 8 for Kramatorsk, in
        # the order the names were listed.
        d = self._dirs(
            "На Сіверському та Краматорському напрямках кількість штурмових "
            "дій окупантів зросла до 13 і восьми відповідно."
        )
        assert d["Siversk"].attacks == 13
        assert d["Kramatorsk"].attacks == 8

    def test_split_figures_are_not_a_shared_total(self):
        # Each figure is that direction's OWN total, so group_size must be 1.
        # Left at 2 the fair-share query would chart 6.5 and 4 — the exact bug
        # this branch exists to prevent.
        d = self._dirs(
            "На Сіверському та Краматорському напрямках кількість штурмових "
            "дій окупантів зросла до 13 і восьми відповідно."
        )
        assert d["Siversk"].attacks_group_size == 1
        assert d["Kramatorsk"].attacks_group_size == 1
        assert d["Siversk"].attacks_group_id is None

    def test_ordinary_paired_anchor_is_untouched(self):
        # Without the marker this is Ukrainian for "15 across both", which is
        # what group_size=2 + fair-share encodes. The branch must not fire.
        d = self._dirs(
            "На Сіверському та Краматорському напрямках відбулося 15 "
            "боєзіткнень."
        )
        assert d["Siversk"].attacks == 15
        assert d["Kramatorsk"].attacks == 15
        assert d["Siversk"].attacks_group_size == 2
        assert d["Siversk"].attacks_group_id == d["Kramatorsk"].attacks_group_id

    def test_falls_back_when_the_figures_dont_match_the_names(self):
        # Two directions, one number: the sentence isn't the shape we think it
        # is, so the shared-total reading is the safer one.
        d = self._dirs(
            "На Сіверському та Краматорському напрямках кількість штурмових "
            "дій окупантів зросла до 13 відповідно."
        )
        assert d["Siversk"].attacks == d["Kramatorsk"].attacks == 13
        assert d["Siversk"].attacks_group_size == 2

    def test_numbers_after_the_marker_are_not_counted(self):
        # The slice stops at "відповідно", so the losses sentence that follows
        # in the real post can't turn a 2-name anchor into a 4-number one.
        d = self._dirs(
            "На Сіверському та Краматорському напрямках кількість штурмових "
            "дій окупантів зросла до 13 і восьми відповідно, втративши 73 "
            "особи загиблими та 122 пораненими."
        )
        assert d["Siversk"].attacks == 13
        assert d["Kramatorsk"].attacks == 8


class TestNumberSequence:
    def test_reads_digits_and_words_in_order(self):
        assert gs._number_sequence("до 13 і восьми") == [13, 8]

    def test_consecutive_number_words_are_one_compound(self):
        assert gs._number_sequence("до двадцять п’ять і восьми") == [25, 8]

    def test_a_non_number_token_ends_a_run(self):
        # "і" separates two values; without the break they'd sum to 21.
        assert gs._number_sequence("тринадцять і вісім") == [13, 8]

    def test_prose_without_numbers_is_empty(self):
        assert gs._number_sequence("кількість штурмових дій окупантів") == []


# ---------------------------------------------------------------------------
# unparsed_count — the coverage flag behind the "possible direction-count gap"
# warning. Every other sanity check fires on a value that looks wrong; this one
# fires on a value that was never extracted at all.
# ---------------------------------------------------------------------------

class TestUnparsedCountFlag:
    def _flagged(self, sentence, mid=42143, date="2026-09-06"):
        text = _wrap_evening(sentence)
        dirs = gs.parse_directions(text, _msg(text, mid=mid), date)
        return {d.direction for d in dirs if d.unparsed_count}

    def test_flags_a_number_no_branch_could_read(self):
        # msg 30203 (2025-10-13): "зупинили одинадцять із тринадцяти ворожих
        # атак" — the total is the SECOND number of an "N of M" pair, a shape
        # nothing reads. The row stores NULL, which is what the flag is for.
        assert self._flagged(
            "Сили оборони зупинили одинадцять із тринадцяти ворожих атак на "
            "Костянтинівському напрямку."
        ) == {"Kostiantynivka"}

    def test_does_not_flag_when_the_count_parsed(self):
        assert self._flagged(
            "На Олександрівському напрямку противник 21 раз атакував позиції "
            "наших підрозділів."
        ) == set()

    def test_does_not_flag_a_paragraph_with_no_number(self):
        # "відбито атаки" — assaults happened, the report never says how many.
        # No parser change can fix that, so flagging it would be permanent noise.
        assert self._flagged(
            "На Времівському напрямку нашими захисниками відбито атаки в "
            "районах населених пунктів Водяне та Урожайне."
        ) == set()

    def test_does_not_flag_a_no_activity_paragraph(self):
        assert self._flagged(
            "На Оріхівському напрямку ворог наступальних дій не проводив, "
            "здійснив 12 обстрілів позицій наших військ."
        ) == set()

    def test_does_not_flag_a_negation_the_sentinel_misses(self):
        # msg 42131 (2026-09-05): "атакувальних дій не проводили" isn't one of
        # the no-activity sentinel's phrasings, so _NO_ASSAULT has to catch it.
        assert self._flagged(
            "На Придніпровському напрямку окупанти атакувальних дій не "
            "проводили, зафіксовано 5 обстрілів."
        ) == set()

    def test_sanity_check_warns_once_naming_the_directions(self, caplog):
        text = _wrap_evening(
            "Сили оборони зупинили одинадцять із тринадцяти ворожих атак на "
            "Олександрівському напрямку."
        )
        msg = _msg(text, mid=30203)
        summary = gs.parse_summary(text, msg)
        dirs = gs.parse_directions(text, msg, summary.date)
        with caplog.at_level(logging.WARNING, logger=gs.log.name):
            gs._sanity_check(summary, dirs, text)
        gaps = [r for r in caplog.records if "no attack count parsed" in r.message]
        assert len(gaps) == 1
        assert "Oleksandrivka" in gaps[0].message
        # Carries an annotation title so annotate_log groups it in the UI.
        assert gaps[0].ingest_ann["title"] == "gsua: possible direction-count gap"
        # …and quotes the sentence. The finding claims a number is in the text
        # and no branch read it; proposing the branch needs the wording, which
        # otherwise lives only in the DB on R2.
        assert "«" in gaps[0].message
        assert "одинадцять із тринадцяти" in gaps[0].message


# ---------------------------------------------------------------------------
# _ua_word_to_num — compound Ukrainian numbers
# ---------------------------------------------------------------------------

class TestUaWordToNum:
    def test_single_word(self):
        assert gs._ua_word_to_num("тринадцять") == 13

    def test_compound_tens_units(self):
        assert gs._ua_word_to_num("сорок чотири") == 44
        assert gs._ua_word_to_num("двадцять один") == 21
        assert gs._ua_word_to_num("тридцять сім") == 37

    def test_drops_leading_non_number(self):
        # Multi-word NUMWORD regex can capture "окупанти шістнадцять"
        # when the noun ("разів") comes after; drop leading non-number tokens.
        assert gs._ua_word_to_num("окупанти шістнадцять") == 16

    def test_instrumental_forms(self):
        # "двома ракетами", "проявилась сімома штурмовими діями" (msg 17121).
        assert gs._ua_word_to_num("двома") == 2
        assert gs._ua_word_to_num("однією") == 1
        assert gs._ua_word_to_num("сімома") == 7
        assert gs._ua_word_to_num("п’ятьма") == 5      # typographic apostrophe

    def test_trailing_non_number_fails(self):
        # But a trailing non-number word means the tail isn't a compound
        # — bail out rather than silently accepting a partial match.
        assert gs._ua_word_to_num("тринадцять днів") is None


# ---------------------------------------------------------------------------
# _normalize_direction — apostrophe variants
# ---------------------------------------------------------------------------

class TestNormalizeDirection:
    def test_ascii_apostrophe(self):
        assert gs._normalize_direction("Куп'янському") == "Kupiansk"

    def test_modifier_apostrophe(self):
        assert gs._normalize_direction("Купʼянському") == "Kupiansk"

    def test_curly_apostrophe(self):
        assert gs._normalize_direction("Куп’янському") == "Kupiansk"

    def test_sloviansk(self):
        # Was completely missing from DIRECTION_NAMES before the audit.
        assert gs._normalize_direction("Слов'янському") == "Sloviansk"

    def test_known_direction(self):
        assert gs._normalize_direction("Покровському") == "Pokrovsk"

    def test_chernihiv_direction(self):
        # msg 15309: paired header "На Чернігівському та Сумському напрямках"
        # — Chernihiv axis reactivated in Jun-2024.
        assert gs._normalize_direction("Чернігівському") == "Chernihiv"

    def test_shakhtarsk_direction(self):
        # msgs 15719, 15733: "На Шахтарському напрямку" — Shakhtarsk front,
        # near Donetsk.
        assert gs._normalize_direction("Шахтарському") == "Shakhtarsk"

    def test_2023_directions(self):
        # Spring-2023 – Feb-2024 sectors (Facebook / kmu.gov.ua backfill),
        # retired before the Telegram archive starts.
        assert gs._normalize_direction("Бахмутському") == "Bakhmut"
        assert gs._normalize_direction("Авдіївському") == "Avdiivka"
        assert gs._normalize_direction("Мар’їнському") == "Marinka"
        assert gs._normalize_direction("Мелітопольському") == "Melitopol"

    def test_slobozhanskyi_typo(self):
        # 06:00 11.05.2024: "На Слобажанському напрямку … відбито 9 атак".
        assert gs._normalize_direction("Слобажанському") == "Slobozhanshchyna"

    def test_unknown_falls_back_to_title_case(self):
        # No DIRECTION_NAMES match → returns Title-cased original
        assert gs._normalize_direction("Невідомому") == "Невідомому"

    def test_slobozhanshchyna_north_south_specificity(self):
        # Regression: DIRECTION_NAMES contains both "слобожанськ" and its
        # N-/S- prefixed cousins. Because `_normalize_direction` does a
        # substring match, iterating in dict-insertion order let the
        # generic key win — all three sectors collapsed into
        # "Slobozhanshchyna". Longest-key-first fixes it. These are
        # geographically distinct General Staff sectors (Sumy border
        # for North, Kharkiv border for South), not the same axis.
        assert gs._normalize_direction("Слобожанському") == "Slobozhanshchyna"
        assert gs._normalize_direction("Північно-Слобожанському") == "N-Slobozhanshchyna"
        assert gs._normalize_direction("Південно-Слобожанському") == "S-Slobozhanshchyna"


# ---------------------------------------------------------------------------
# Sanity-check warnings (via pytest's caplog)
# ---------------------------------------------------------------------------

class TestSanityCheck:
    def test_warns_on_unmapped_direction(self, caplog):
        # Fictional direction "Кременецькому" — would not match any
        # DIRECTION_NAMES entry, so it should produce a WARN at upsert time.
        text = _wrap_evening(
            "На Кременецькому напрямку противник тричі намагався просунутися."
        )
        msg = _msg(text, mid=99999)
        summary = gs.parse_summary(text, msg)
        directions = gs.parse_directions(text, msg, summary.date)
        # Confirm the parser actually emitted the unmapped label
        assert any(d.direction == "Кременецькому" for d in directions)
        with caplog.at_level(logging.WARNING, logger=gs.log.name):
            gs._sanity_check(summary, directions)
        assert any(
            "unmapped direction" in r.message and "Кременецькому" in r.message
            for r in caplog.records
        )

    def test_no_warning_for_known_directions(self, caplog):
        text = _wrap_evening(
            "На Покровському напрямку противник тричі намагався просунутися."
        )
        msg = _msg(text)
        summary = gs.parse_summary(text, msg)
        directions = gs.parse_directions(text, msg, summary.date)
        with caplog.at_level(logging.WARNING, logger=gs.log.name):
            gs._sanity_check(summary, directions)
        assert not any("unmapped direction" in r.message for r in caplog.records)

    def test_clears_combat_when_less_than_max_direction_attacks(self, caplog):
        # Mathematically impossible: the global is the sum of per-direction
        # attacks, so it must be ≥ max individual direction. When it isn't,
        # the parser almost certainly grabbed a per-direction value as the
        # global (e.g. branch 1a hitting "N бойових зіткнень" inside a "На
        # X напрямку…" section). The sanity check nulls the bad value.
        summary = SimpleNamespace(
            source="telegram", source_id="99998",
            message_date="2024-05-14T17:00:00+00:00",
            snapshot_at="2024-05-14T17:00:00",
            combat_engagements=9,        # suspicious: smaller than a single direction
            part=None,
            notes=None,
        )
        directions = [
            gs.DirectionEntry(direction="Kupiansk", attacks=13, ongoing=None),
            gs.DirectionEntry(direction="Pokrovsk", attacks=8, ongoing=None),
        ]
        with caplog.at_level(logging.WARNING, logger=gs.log.name):
            gs._sanity_check(summary, directions)
        assert summary.combat_engagements is None
        assert any(
            "< max direction attacks" in r.message for r in caplog.records
        )

    def test_recovers_combat_via_skip_branch_1a(self, caplog):
        # msg 14648 archetype: global aggregate uses branch-4 phrasing
        # ("збільшилась до 93") but branch 1a (unanchored separated form)
        # grabs a per-direction "9 бойових зіткнень" first. Sanity check
        # detects the impossibility (combat < max direction) and re-runs
        # the chain with branch 1a skipped — branch 4 then catches 93.
        text = (
            "Оперативна інформація станом на 17.00 14.05.2024 щодо російського вторгнення\n"
            "Протягом поточної доби кількість боєзіткнень збільшилась до 93.\n"
            "На Куп'янському напрямку противник завдав авіаудару в районі Сергіївки. "
            "Станом на цей час загалом зафіксовано 9 бойових зіткнень. "
            "Загарбники здійснили 13 атак."
        )
        summary = SimpleNamespace(
            source="telegram", source_id="99996",
            message_date="2024-05-14T17:00:00+00:00",
            snapshot_at="2024-05-14T17:00:00",
            combat_engagements=9,         # branch 1a's wrong grab
            part=None,
            notes=None,
        )
        directions = [
            gs.DirectionEntry(direction="Kupiansk", attacks=13, ongoing=None),
        ]
        with caplog.at_level(logging.WARNING, logger=gs.log.name):
            gs._sanity_check(summary, directions, text)
        assert summary.combat_engagements == 93
        assert any(
            "93" in r.message and ("recovered" in r.message or "branch 4 probe" in r.message)
            for r in caplog.records
        )

    def test_branch4_probe_overrides_branch3_per_direction_grab(self, caplog):
        # msg 18500 archetype: branch 3 grabs a per-direction "окупанти
        # здійснили 15 спроб" while the global is the kil_kist form
        # "кількість ворожих атак зросла до 102". Sanity check's
        # branch-4 probe should detect this and prefer the kil_kist value.
        # NB: max(directions.attacks) is small here (2) — the
        # impossibility check (combat < max) does NOT fire (15 > 2), so
        # the recovery path must come from the branch-4 probe instead.
        text = (
            "Оперативна інформація станом на 16.00 07.11.2024 щодо російського вторгнення\n"
            "За сьогодні кількість ворожих атак зросла до 102. Основні зусилля окупанти прикладають на Курахівському напрямку.\n"
            "На Покровському напрямку з початку доби окупанти здійснили 15 спроб потіснити наших захисників."
        )
        summary = SimpleNamespace(
            source="telegram", source_id="99995",
            message_date="2024-11-07T16:00:00+00:00",
            snapshot_at="2024-11-07T16:00:00",
            combat_engagements=15,        # branch 3 misparse
            part=None,
            notes=None,
        )
        directions = [
            gs.DirectionEntry(direction="Toretsk", attacks=2, ongoing=None),
        ]
        with caplog.at_level(logging.WARNING, logger=gs.log.name):
            gs._sanity_check(summary, directions, text)
        assert summary.combat_engagements == 102
        assert any("branch 4 probe" in r.message for r in caplog.records)

    def test_keeps_combat_when_at_least_max_direction_attacks(self, caplog):
        # Healthy case: global ≥ max direction. No nulling, no warning.
        summary = SimpleNamespace(
            source="telegram", source_id="99997",
            message_date="2024-05-14T17:00:00+00:00",
            snapshot_at="2024-05-14T17:00:00",
            combat_engagements=80,
            part=None,
            notes=None,
        )
        directions = [
            gs.DirectionEntry(direction="Kupiansk", attacks=13, ongoing=None),
            gs.DirectionEntry(direction="Pokrovsk", attacks=27, ongoing=None),
        ]
        with caplog.at_level(logging.WARNING, logger=gs.log.name):
            gs._sanity_check(summary, directions)
        assert summary.combat_engagements == 80
        assert not any(
            "< max direction attacks" in r.message for r in caplog.records
        )


class TestMetricCoverageCheck:
    """A metric the report states but the parser doesn't read stores NULL, and
    NULL is indistinguishable from "not reported" once it's in the DB. These
    lock in which report is expected to carry what."""

    _FULL_BODY = (
        "Противник завдав 87 авіаційних ударів, скинувши 317 керованих "
        "авіабомб, застосував 10 816 дронів-камікадзе та здійснив "
        "2723 обстріли населених пунктів. "
        "За минулу добу Сили оборони уразили 11 районів зосередження."
    )

    def _check(self, caplog, hour: str, body: str):
        text = (
            f"Оперативна інформація станом на {hour} 02.05.2026 щодо російського вторгнення\n"
            "Протягом минулої доби зафіксовано 236 бойових зіткнень.\n"
            f"{body}\n"
            "На Покровському напрямку відбито 12 атак."
        )
        msg = _msg(text)
        summary = gs.parse_summary(text, msg)
        dirs = gs.parse_directions(text, msg, summary.date)
        with caplog.at_level(logging.WARNING, logger=gs.log.name):
            gs._sanity_check(summary, dirs, text)
        return [r.message for r in caplog.records if "is missing" in r.message]

    def test_complete_morning_report_is_silent(self, caplog):
        assert self._check(caplog, "08:00", self._FULL_BODY) == []

    def test_missing_kamikaze_is_reported(self, caplog):
        body = self._FULL_BODY.replace(
            "застосував 10 816 дронів-камікадзе та ", ""
        )
        msgs = self._check(caplog, "08:00", body)
        assert len(msgs) == 1 and "kamikaze_drones" in msgs[0]

    def test_several_missing_metrics_are_reported_together(self, caplog):
        msgs = self._check(caplog, "08:00", "Ворог продовжував наступальні дії.")
        assert len(msgs) == 1
        for field in (
            "air_strikes", "kabs_dropped", "kamikaze_drones",
            "shellings", "targets_destroyed",
        ):
            assert field in msgs[0]

    def test_evening_report_is_not_expected_to_hit_targets(self, caplog):
        # The "Сили оборони уразили" line is a morning-report thing — absent
        # from 86% of evening reports, so warning on it there is pure noise.
        body = self._FULL_BODY.replace(
            "За минулу добу Сили оборони уразили 11 районів зосередження.", ""
        )
        assert self._check(caplog, "22:00", body) == []
        assert "targets_destroyed" in self._check(caplog, "08:00", body)[0]

    def test_midday_interim_report_is_exempt(self, caplog):
        # The 16:00 report carries the engagement count and little else;
        # ~570 archived ones are correct with every other field NULL.
        assert self._check(caplog, "16:00", "Ворог продовжував наступальні дії.") == []

    def test_unfamiliar_hour_says_so_instead_of_staying_quiet(self, caplog):
        text = (
            "Оперативна інформація станом на 11:00 02.05.2026 щодо російського вторгнення\n"
            "Протягом минулої доби зафіксовано 236 бойових зіткнень.\n"
            "На Покровському напрямку відбито 12 атак."
        )
        msg = _msg(text)
        summary = gs.parse_summary(text, msg)
        with caplog.at_level(logging.WARNING, logger=gs.log.name):
            gs._sanity_check(summary, [], text)
        assert any("unfamiliar snapshot hour" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# Edit versioning — an edited post adds a new version; reads use the latest
# ---------------------------------------------------------------------------

def _report_text(ce: int, pokrovsk: int = 5) -> str:
    return (
        "Оперативна інформація станом на 22:00 01.05.2026 щодо російського вторгнення\n"
        f"Загалом від початку цієї доби відбулося {ce} бойових зіткнень.\n"
        f"На Покровському напрямку противник здійснив {pokrovsk} атак."
    )


def _ingest(conn, text: str, mid: int = 99999, posted: str = "2026-05-01T23:00:00+00:00") -> bool:
    msg = _msg(text, mid, posted)
    summary = gs.parse_summary(text, msg)
    dirs = gs.parse_directions(text, msg, summary.date)
    return gs.upsert_report(conn, summary, dirs, text, f"https://t.me/x/{mid}")


def _latest_ce(conn, source_id="99999"):
    return conn.execute(
        """SELECT combat_engagements FROM posts p WHERE source_id = ?
           AND NOT EXISTS (SELECT 1 FROM posts n WHERE n.source = p.source
                           AND n.source_id = p.source_id AND n.scraped_at > p.scraped_at)""",
        (source_id,),
    ).fetchone()[0]


class TestVersioning:
    def test_fresh_db_is_versioned_schema(self, tmp_path):
        conn = gs.open_db(tmp_path / "g.db")
        pk = {r[1] for r in conn.execute("PRAGMA table_info(posts)") if r[5] > 0}
        dpk = {r[1] for r in conn.execute("PRAGMA table_info(directions)") if r[5] > 0}
        conn.close()
        assert pk == {"source", "source_id", "scraped_at"}
        assert dpk == {"source", "source_id", "scraped_at", "direction"}

    def test_edit_adds_version_latest_wins(self, tmp_path):
        conn = gs.open_db(tmp_path / "g.db")
        assert _ingest(conn, _report_text(100)) is True    # new post
        assert _ingest(conn, _report_text(100)) is False   # unchanged text → no-op
        assert _ingest(conn, _report_text(140)) is True     # edited → new version
        conn.commit()
        versions = conn.execute(
            "SELECT COUNT(*) FROM posts WHERE source_id='99999'").fetchone()[0]
        assert versions == 2                  # both kept, nothing overwritten
        assert _latest_ce(conn) == 140        # latest version wins
        conn.close()

    def test_reports_changed_only_when_a_version_was_stored(self, tmp_path, monkeypatch):
        # What the workflow gates the full DB's upload on (GITHUB_OUTPUT).
        out = tmp_path / "gh_output"
        monkeypatch.setenv("GITHUB_OUTPUT", str(out))
        db = tmp_path / "g.db"

        conn = gs.open_db(db)
        assert _ingest(conn, _report_text(100)) is True
        conn.commit()
        assert gs.report_changed(conn) is True
        conn.close()

        # A later run re-scrapes the same post unchanged: nothing to upload.
        conn = gs.open_db(db)
        assert _ingest(conn, _report_text(100)) is False
        conn.commit()
        assert gs.report_changed(conn) is False
        conn.close()

        # …and then an edit: a new version is a change.
        conn = gs.open_db(db)
        assert _ingest(conn, _report_text(140)) is True
        conn.commit()
        assert gs.report_changed(conn) is True
        conn.close()

        assert out.read_text().splitlines() == ["changed=true", "changed=false", "changed=true"]

    def test_directions_versioned_with_post(self, tmp_path):
        conn = gs.open_db(tmp_path / "g.db")
        _ingest(conn, _report_text(100, pokrovsk=5))
        _ingest(conn, _report_text(140, pokrovsk=9))  # edit changes a direction too
        conn.commit()
        # directions kept per version; the latest-post join yields the new value.
        latest_attacks = conn.execute(
            """SELECT d.attacks FROM directions d
               JOIN posts p ON p.source=d.source AND p.source_id=d.source_id
                            AND p.scraped_at=d.scraped_at
               WHERE d.direction='Pokrovsk' AND p.source_id='99999'
                 AND NOT EXISTS (SELECT 1 FROM posts n WHERE n.source=p.source
                                 AND n.source_id=p.source_id AND n.scraped_at>p.scraped_at)"""
        ).fetchone()[0]
        total_dir_versions = conn.execute(
            "SELECT COUNT(*) FROM directions WHERE source_id='99999' AND direction='Pokrovsk'"
        ).fetchone()[0]
        conn.close()
        assert latest_attacks == 9
        assert total_dir_versions == 2        # one Pokrovsk row per version, both retained


# ---------------------------------------------------------------------------
# check_db — whole-table checks that outgrew _sanity_check (one post at a time)
# ---------------------------------------------------------------------------

class TestCheckDb:
    def _db(self, tmp_path, rows):
        """rows: (date, source_id, missile_strikes, missiles_used)"""
        conn = gs.open_db(tmp_path / "g.db")
        for date, sid, strikes, used in rows:
            conn.execute(
                "INSERT INTO posts (source, source_id, date, message_date, text, "
                "url, missile_strikes, missiles_used, scraped_at) "
                "VALUES ('telegram', ?, ?, ?, 'x', 'u', ?, ?, ?)",
                (sid, date, f"{date}T22:00:00+00:00", strikes, used,
                 f"{date}T23:00:00+00:00"),
            )
        conn.commit()
        return conn

    def _notices(self, caplog):
        return [r for r in caplog.records
                if "only one of the missile fields" in r.message]

    def test_flags_a_date_with_one_field_set(self, tmp_path, caplog):
        conn = self._db(tmp_path, [("2026-05-01", "1", 3, None)])
        with caplog.at_level(logging.WARNING, logger=check_db.log.name):
            assert check_db.check_missile_field_asymmetry(conn, "2026-01-01") == 1
        conn.close()
        rec = self._notices(caplog)[0]
        assert "missile_strikes=3, missiles_used=∅" in rec.message
        # Advisory, not a warning: the two fields legitimately differ, and a
        # yellow annotation here would train people to ignore the panel.
        assert rec.ingest_ann["level"] == "notice"

    def test_the_finding_quotes_the_missile_sentence(self, tmp_path, caplog):
        conn = self._db(tmp_path, [("2026-05-01", "1", 1, None)])
        conn.execute(
            "UPDATE posts SET text = ?",
            ("Обстановка суттєво не змінилася. Противник завдав одного "
             "ракетного удару по цивільній інфраструктурі. Втрати живої сили "
             "ворога зросли.",),
        )
        conn.commit()
        with caplog.at_level(logging.WARNING, logger=check_db.log.name):
            check_db.check_missile_field_asymmetry(conn, "2026-01-01")
        conn.close()
        msg = self._notices(caplog)[0].message
        # The missile clause is what tells a reader whether the empty field is
        # a parser gap or a genuine omission.
        assert "ракетного удару" in msg
        # …and only that clause: quoting the whole report would bury it, and the
        # equipment-loss list is where the bare "N ракет" the parser deliberately
        # ignores lives.
        assert "Обстановка" not in msg
        assert "Втрати живої сили" not in msg

    def test_quotes_the_post_that_supplied_the_figure(self, tmp_path, caplog):
        # 2026-09-30 as published: the evening interim said two strikes, the
        # morning final 22. The day's figure is the final's 22, so the quote
        # must be the final's — quoting the interim's "двох" beside "=22" made a
        # correct parse read as a misparse in the annotations panel.
        conn = self._db(tmp_path, [
            ("2026-09-30", "42429", 2, None),
            ("2026-09-30", "42433", 22, None),
        ])
        for sid, snap, text in (
            ("42429", "2026-09-30T22:00:00",
             "Противник завдав двох ракетних ударів, здійснив 54 авіаційні удари."),
            ("42433", "2026-10-01T08:00:00",
             "Вчора противник завдав 22 ракетних та 78 авіаційних ударів."),
        ):
            conn.execute("UPDATE posts SET snapshot_at = ?, text = ? "
                         "WHERE source_id = ?", (snap, text, sid))
        conn.commit()
        with caplog.at_level(logging.WARNING, logger=check_db.log.name):
            assert check_db.check_missile_field_asymmetry(conn, "2026-01-01") == 1
        conn.close()
        msg = self._notices(caplog)[0].message
        assert "missile_strikes=22, missiles_used=∅" in msg
        assert "22 ракетних та 78" in msg
        assert "двох" not in msg

    def test_a_stripped_text_column_leaves_the_message_alone(self, tmp_path, caplog):
        # The normal case against an `.app.db`, whose posts.text is blanked. The
        # finding must read as it did before rather than claim the source was
        # silent.
        conn = self._db(tmp_path, [("2026-05-01", "1", 1, None)])
        conn.execute("UPDATE posts SET text = ''")
        conn.commit()
        with caplog.at_level(logging.WARNING, logger=check_db.log.name):
            assert check_db.check_missile_field_asymmetry(conn, "2026-01-01") == 1
        conn.close()
        msg = self._notices(caplog)[0].message
        assert msg.endswith("missiles_used=∅).")
        assert "«" not in msg

    def test_ignores_a_date_with_both_or_neither(self, tmp_path, caplog):
        conn = self._db(tmp_path, [
            ("2026-05-01", "1", 3, 7),
            ("2026-05-02", "2", None, None),
        ])
        with caplog.at_level(logging.WARNING, logger=check_db.log.name):
            assert check_db.check_missile_field_asymmetry(conn, "2026-01-01") == 0
        conn.close()
        assert self._notices(caplog) == []

    def test_merges_the_days_posts_before_judging(self, tmp_path, caplog):
        # The midday report carries strikes, the evening one carries missiles.
        # Per-post this looks like two half-filled reports; per DAY it's whole,
        # which is why the check can't live in _sanity_check.
        conn = self._db(tmp_path, [
            ("2026-05-01", "1", 3, None),
            ("2026-05-01", "2", None, 9),
        ])
        with caplog.at_level(logging.WARNING, logger=check_db.log.name):
            assert check_db.check_missile_field_asymmetry(conn, "2026-01-01") == 0
        conn.close()

    def test_respects_since(self, tmp_path, caplog):
        conn = self._db(tmp_path, [("2026-05-01", "1", 3, None)])
        with caplog.at_level(logging.WARNING, logger=check_db.log.name):
            assert check_db.check_missile_field_asymmetry(conn, "2026-06-01") == 0
        conn.close()

    def test_reads_the_latest_edit_version_only(self, tmp_path, caplog):
        # An edit that filled the missing field must clear the notice.
        conn = gs.open_db(tmp_path / "g.db")
        for scraped, used in (("2026-05-01T23:00:00+00:00", None),
                              ("2026-05-02T09:00:00+00:00", 9)):
            conn.execute(
                "INSERT INTO posts (source, source_id, date, message_date, text, "
                "url, missile_strikes, missiles_used, scraped_at) "
                "VALUES ('telegram', '1', '2026-05-01', '2026-05-01T22:00:00+00:00', "
                "'x', 'u', 3, ?, ?)",
                (used, scraped),
            )
        conn.commit()
        with caplog.at_level(logging.WARNING, logger=check_db.log.name):
            assert check_db.check_missile_field_asymmetry(conn, "2026-01-01") == 0
        conn.close()
