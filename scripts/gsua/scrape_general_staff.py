"""
Telegram Scraper for Ukrainian General Staff Operational Reports
================================================================

Scrapes messages from the @GeneralStaffZSU Telegram channel,
identifies daily operational situation reports, extracts structured
data (combat engagements, strikes, losses by direction), and stores
them in a SQLite database.

Requirements:
    pip install telethon python-dotenv

Setup:
    1. Get your own Telegram API credentials at https://my.telegram.org
    2. Create a .env file (or set environment variables):
         TELEGRAM_API_ID=your_api_id
         TELEGRAM_API_HASH=your_api_hash
    3. Run: python scrape_general_staff.py
    4. On first run you'll be prompted to log in with your phone number.

Output:
    output/ru-attacks-gsua.db, with two tables:
      - posts      : one row per operational report; PK is (source, source_id).
                     Multiple rows per `date` are expected (evening
                     report + next-morning wrap-up + later corrections).
      - directions : one row per (source, source_id, direction).

    Re-running the script appends new posts and overrides existing
    ones (matched by (source, source_id)), so edited posts get reparsed.
"""

# Defers all annotations to strings (PEP 563), so the `Message` /
# `TelegramClient` type hints below don't require telethon at import time —
# only the Telegram code path (scrape/main) imports it lazily. This lets the
# Nitter→Facebook path run with just playwright installed.
from __future__ import annotations

import argparse
import os
import re
import sqlite3
import asyncio
import html
import logging
import sys
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

# Channel publishes in Kyiv local time. Used to detect mis-typed snapshot
# headers by comparing the header's calendar date against the Kyiv-local date
# of the Telegram message timestamp.
KYIV_TZ = ZoneInfo("Europe/Kyiv")
from dataclasses import dataclass

# telethon is imported lazily inside scrape()/main() (the only Telegram-path
# code). Type-only references stay available to type checkers here.
if TYPE_CHECKING:
    from telethon import TelegramClient
    from telethon.tl.types import Message

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

CHANNEL = "GeneralStaffZSU"

API_ID = os.environ.get("TELEGRAM_API_ID")
API_HASH = os.environ.get("TELEGRAM_API_HASH")
SESSION_NAME = "gs_scraper_session"

# How far back to scrape (None = everything)
SCRAPE_SINCE = None  # e.g. datetime(2024, 1, 1, tzinfo=timezone.utc)

# Rate limiting — be gentle with Telegram's API
BATCH_PAUSE = 1.0           # seconds to sleep every BATCH_SIZE messages
BATCH_SIZE = 100            # Telethon fetches 100 msgs per API call by default
FLOOD_WAIT_MARGIN = 5       # extra seconds to add on top of Telegram's wait time

# Checkpoint file — lets you resume if interrupted
CHECKPOINT_FILE = Path("output/.checkpoint")

OUTPUT_DIR = Path("output")
# Filename overridable via env so the CI workflow controls it in one place.
DB_PATH = OUTPUT_DIR / os.environ.get("GSUA_DB_NAME", "ru-attacks-gsua.db")
LOG_LEVEL = logging.INFO

# Shared diagnostics sink: same stderr output as before, plus a JSONL record
# per WARNING when $INGEST_LOG is set, which scripts/annotate_log.py turns into
# GitHub annotations after the run. `scripts/` isn't a package and these
# scripts run with cwd set to their own directory, so the parent has to go on
# sys.path explicitly.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ingest_log import ann, excerpt, get_logger  # noqa: E402

log = get_logger("gsua", LOG_LEVEL)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class DailySummary:
    """Top-level numbers from a single operational report."""
    source: str = "telegram"     # 'telegram' | 'facebook'
    source_id: str = ""          # Telegram message_id or FB story_fbid, as text
    date: str = ""               # day the report is *about* (Kyiv local)
    message_date: str = ""       # source post timestamp (UTC, from the message)
    snapshot_at: str | None = None  # "станом на HH:MM D MONTH YYYY" parsed → ISO (Kyiv local, naive)
    combat_engagements: int | None = None
    missile_strikes: int | None = None
    missiles_used: int | None = None
    air_strikes: int | None = None
    kabs_dropped: int | None = None
    kamikaze_drones: int | None = None
    shellings: int | None = None
    mlrs_shellings: int | None = None
    targets_destroyed: int | None = None  # UA combined (aviation+missile+artillery) targets hit
    notes: str | None = None  # free-text marker for parser corrections (e.g. header typos)
    part: str | None = None   # "1/2", "2/2", … when the post is one of a multipart split; else NULL


@dataclass
class DirectionEntry:
    """Per-direction breakdown from an operational report.

    `attacks_group_size` / `attacks_group_id` capture paired-anchor prose like
    "На X і Y напрямках відбулося N боєзіткнень" — Ukrainian grammatically
    marks these as a plural summary ("on the directions"), not "N per each",
    so the raw N is a total shared across the group. Solo mentions have
    `group_size = 1` and `group_id = NULL`; paired mentions get
    `group_size = k` (number of directions in that anchor) and a per-post
    `group_id` shared by all rows in the group. Downstream queries compute
    fair-share as `attacks * 1.0 / attacks_group_size`.

    The exception is a "respectively" anchor — "…зросла до 13 і восьми
    відповідно" — which states one figure PER direction. Those rows carry each
    direction's own value with `group_size = 1`, because fair-share would halve
    numbers that were never shared. See `_respective_counts`.
    """
    date: str = ""
    source: str = "telegram"
    source_id: str = ""
    direction: str = ""
    attacks: int | None = None
    ongoing: int | None = None
    attacks_group_size: int = 1
    attacks_group_id: int | None = None
    # Diagnostic only — NOT persisted (the INSERT names its columns). True when
    # the paragraph reports an assault but no branch could read a number out of
    # it, i.e. a suspected parser gap. _sanity_check turns it into a WARNING.
    unparsed_count: bool = False
    # The sentence that gap was found in, so the warning can quote it. Also
    # diagnostic only. Without it the finding says a number is in the text and
    # then makes you go to R2 to see which — see ingest_log.excerpt.
    unparsed_text: str = ""


# ---------------------------------------------------------------------------
# Detection: is this an operational situation report?
# ---------------------------------------------------------------------------

# The GS posts multiple types of content. The operational reports typically
# contain phrases like "оперативна інформація" or "бойових зіткнень".
# The morning wrap-up (~08:00) often starts with "Оперативна інформація
# станом на 08:00" and lists the previous day's totals.

OPERATIONAL_REPORT_PATTERNS = [
    r"(?i)оперативна\s+інформація",
    # Accept both the separated form ("бойових зіткнень") and the compound
    # spelling ("боєзіткнення") that the channel uses in shorter updates.
    r"(?i)бо(?:йов(?:их|і|е)\s+зіткнен|єзіткнен)",
    # Daily ("протягом минулої доби") and intraday ("від/з початку (цієї) доби").
    # Spring-2023 morning reports also open with a bare "Минулої доби" / "за
    # минулу добу" and count "атак" instead of engagements (06:00 03.05.2023).
    r"(?i)(?:протягом|від\s+початку|з\s+початку)\s+(?:минулої\s+|цієї\s+)?доби"
    r"|минулої\s+доби|за\s+минулу\s+добу",
]
# A bare "станом на HH:MM" used to be a 4th signal, but it false-matched
# non-report posts that *quote* a timestamp (e.g. Сирський's Pokrovsk operation
# briefings reference "станом на 06.00 13 жовтня 2025 року"). Real operational
# reports always say "Оперативна інформація" verbatim — patterns 1 + (2 or 3)
# cover them without that loose extra match.


def _strip_markdown(text: str) -> str:
    """Drop Markdown bold delimiters before regex matching.

    Late-2024 posts used **bold** liberally around the header phrase,
    direction names, and even bare numbers ("**190** бойових зіткнень").
    Stripping is safe everywhere — we never need to *match* on **, only
    around it. The original (un-stripped) text is still what gets stored.
    """
    return text.replace("**", "")


def is_operational_report(text: str) -> bool:
    """Return True if the message looks like an operational situation report.

    Requirements:
      1. Contains the literal phrase "Оперативна інформація" (every real
         situation report uses it verbatim; filters out press statements
         and commander quotes like msgs 23523, 30252).
      2. Contains a parseable "станом на HH:MM …" header (filters out
         specialised non-daily reports like msg 19345 — ОСУВ "Хортиця").
      3. Matches at least one of the body patterns (бо… зіткнень / від
         початку доби / etc.).
    """
    text = _strip_markdown(text)
    if not re.search(OPERATIONAL_REPORT_PATTERNS[0], text):
        return False
    if not SNAPSHOT_RE.search(text):
        return False
    other_matches = sum(1 for p in OPERATIONAL_REPORT_PATTERNS[1:] if re.search(p, text))
    return other_matches >= 1


# Snapshot header — accepts either Ukrainian-month form ("9 травня 2026") or
# the dotted numeric form ("09.05.2026") that the channel currently uses.
SNAPSHOT_RE = re.compile(
    r"станом\s+на\s+(\d{1,2})[:.](\d{2})\s+"
    r"(?:"
    r"(\d{1,2})\s+(\w+)\s+(\d{4})"             # 9 травня 2026
    r"|"
    r"(\d{1,2})[\./](\d{1,2})[\./](\d{4})"     # 09.05.2026
    r")",
    re.IGNORECASE,
)

# Day-of-coverage markers. When present they override the hour heuristic.
PREV_DAY_MARKERS = re.compile(
    r"(?i)(?:протягом\s+)?минулої\s+доби|за\s+минулу\s+добу|вчорашньої\s+доби"
)
SAME_DAY_MARKERS = re.compile(
    r"(?i)(?:від|з)\s+початку\s+(?:цієї\s+)?доби"
)


def _parse_snapshot(
    text: str, msg_date: datetime | None = None
) -> tuple[str | None, str | None, str | None]:
    """Parse 'станом на …' header → (report_date, snapshot_at_iso, note).

    `report_date` is the day the post is *about*. Prefer textual markers
    ("минулої доби" → previous day, "від початку доби" → same day) and fall
    back to the hour heuristic (hour < 12 → previous day) when neither is
    present.

    `note` is a free-text marker for parser corrections — populated only when
    the channel mis-typed the header date. We detect that case by comparing
    the header's calendar date against the Kyiv-local date of `msg_date`;
    posts are normally published within ~3 hours of their snapshot, so any
    day-level disagreement is a typo. When that happens, we trust the message
    timestamp and rewrite `snapshot_at` accordingly.
    """
    text = _strip_markdown(text)
    m = SNAPSHOT_RE.search(text)
    if not m:
        return None, None, None
    hour, minute = int(m.group(1)), int(m.group(2))
    if m.group(3):  # Ukrainian-month branch
        day, year = int(m.group(3)), int(m.group(5))
        month = UA_MONTHS.get(m.group(4).lower())
        if not month:
            return None, None, None
    else:           # numeric DD.MM.YYYY branch
        day, month, year = int(m.group(6)), int(m.group(7)), int(m.group(8))

    snapshot = datetime(year, month, day, hour, minute)
    note: str | None = None

    # Header sanity check: the message must have been posted on (or right
    # before) the day the header claims, in Kyiv local time.
    if msg_date is not None:
        # Compare the header timestamp (Kyiv local) against the message
        # timestamp (UTC) — they should agree to within a few hours since the
        # channel posts at or shortly after the snapshot time. Use a 12-hour
        # threshold: well above legitimate late posts (which sometimes cross
        # midnight, see msg 28416 = 2h late into Aug 30 for a 22:00 Aug 29
        # report) and well below day-level typos (always ≥24h off).
        snapshot_kyiv = snapshot.replace(tzinfo=KYIV_TZ)
        hours_off = (msg_date - snapshot_kyiv).total_seconds() / 3600
        if abs(hours_off) > 12:
            kyiv_date = msg_date.astimezone(KYIV_TZ).date()
            corrected = datetime.combine(kyiv_date, snapshot.time())
            note = (
                f"header_typo: header claimed "
                f"{snapshot.date().isoformat()} {snapshot.strftime('%H:%M')}; "
                f"corrected to {kyiv_date.isoformat()} from message_date"
            )
            snapshot = corrected

    report_day = snapshot.date()
    if PREV_DAY_MARKERS.search(text):
        report_day -= timedelta(days=1)
    elif SAME_DAY_MARKERS.search(text):
        pass
    elif hour < 12:
        report_day -= timedelta(days=1)
    return report_day.isoformat(), snapshot.isoformat(), note


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def _digits(raw: str) -> str:
    """Strip every kind of whitespace out of a captured number string.

    The General Staff writes thousands separated by a space, but *which* space
    varies with whatever editor produced the post: a plain U+0020, a NBSP
    (U+00A0), and since July 2025 a NARROW NO-BREAK SPACE (U+202F, "4 082").
    Stripping only the first two \u2014 which is what this did until 2026-09 \u2014
    left `int()` to raise on the third, and both callers below swallow the
    ValueError as "no number found". The regexes matched fine; the value was
    dropped in the conversion, silently, on 113 posts.

    `\\s` covers the whole family, so a fourth separator (thin space, figure
    space, \u2026) can't reopen the same hole.
    """
    return re.sub(r"\s", "", raw)


# Up to three whole words between a count and the noun it counts, on one line
# and containing no digit — so a pattern anchored on the noun can tolerate
# "N ворожих ударів <noun>" or "N раз окупанти атакували <noun>" without the
# count being allowed to come from a neighbouring sentence. Lazy, so the
# NEAREST number to the noun wins when several fit.
#
# A scale word is excluded from the gap: "майже 1,5 тисячі дронів-камікадзе"
# would otherwise match with the gap holding "тисячі" and the count reading as
# the 5 after the decimal comma — 1500 stored as 5. Blocking it lets the
# phrase fall through to `_scaled_counts`, which knows what to do with it.
_COUNT_GAP = r"(?:(?!тисяч|сотень|сотні)[^\W\d]\w*,?[^\S\n]+){0,3}?"


# Lead-in for a count that must come from the report's AGGREGATE paragraph:
# start of a line, then up to 500 characters that contain none of the markers
# of a per-direction block ("напрямк"), the Kursk sub-section or a named
# operation ("операц"). Deliberately not anchored on a "На " opener —
# legitimate aggregates lead with "На даний час за поточну добу…" (msg 16781).
#
# The Kursk stem is `Кур(?:щ|ськ)`, not just `Курщ`: the sub-section heads
# with "Курщина" in some reports and "В Курській області" in others, and the
# latter spelling let 21 Kursk-sector shelling counts through as daily totals.
# Widening it costs nothing — a "Курському напрямку" paragraph is already
# rejected by `напрямк`.
_AGG_LEAD = r"(?:^|\n)\s*(?:(?!напрямк|Кур(?:щ|ськ)|операц)[^\n]){0,500}?"


# The shellings noun, with the one adjective the GS puts between the count and
# it ("5062 артилерійських обстрілів", 494 posts). ONLY that stem is allowed
# through: a generic `\w+` would swallow "N разів обстрілював" and the
# "N тисяч обстрілів" multiplier, reading the multiplier as the count. Even
# the one other real adjective — "365 ворожих обстрілів", 2 posts — costs more
# than it wins: in msg 37190 it sits in a ceasefire-violation list ahead of the
# day's actual total and would replace 2947 with 365.
#
# The trailing lookaheads are the MLRS guard: a count immediately followed by
# "з/із реактивних…" is the MLRS sub-count wearing the total's clothes
# (msg 14633, "здійснив 51 обстріл з реактивних систем").
# A round figure given as "<N> тисяч/сотень <noun>" — "понад чотири тисячі
# обстрілів", "близько півтори тисячі дронів-камікадзе", "сім сотень ударів
# дронами-камікадзе", or a bare "понад тисячу дронів-камікадзе" with no
# multiplier at all. `N` may be a digit, a decimal with the Ukrainian comma,
# or a number word.
_SCALE_WORD = r"(?:тисяч\w*|сотень|сотні)"
_NUM_TOKEN = r"[\w'ʼ’]+|\d+(?:[.,]\d+)?"
# Everything between the multiplier and whatever precedes it: at most three
# whitespace-separated word tokens, lazily, so the multiplier's own count is
# the last of them. A comma ends the run, which is what keeps this from
# reaching back into the previous clause ("скинув 45 КАБ, понад сім сотень…").
_SCALE_LEAD = rf"((?:(?:{_NUM_TOKEN})[^\S\n]+){{0,3}}?)"
# "півтори" (one and a half) is not in UA_NUM: it is a fraction, and the dict
# maps whole numbers used as plain counts.
_HALVES = {"півтори": 1.5, "півтора": 1.5}


def _scale_multiplier(lead: str) -> float | None:
    """The count in front of a "тисяч"/"сотень" multiplier.

    Reads the RIGHTMOST run of number tokens, so a hedge or an unrelated noun
    earlier in `lead` can't contribute ("більш як три тисячі" → 3). An empty
    run means the multiplier stands alone — "понад тисячу" is one thousand,
    not zero.
    """
    tokens = lead.split()
    run: list[str] = []
    while tokens:
        tok = tokens[-1].lower().replace("ʼ", "'").replace("’", "'")
        if re.fullmatch(r"\d+(?:[.,]\d+)?", tok):
            return float(tok.replace(",", "."))
        if tok in _HALVES:
            return _HALVES[tok]
        if UA_NUM.get(tok) is None:
            break
        run.insert(0, tok)
        tokens.pop()
    if not run:
        return 1.0
    n = _ua_word_to_num(" ".join(run))
    return None if n is None else float(n)


def _scaled_counts(text: str, noun: str, lead: str = ""):
    """Yield `(position, value)` for each "<N> тисяч/сотень <noun>" in `text`.

    A number word may follow the multiplier and adds to it — "понад тисячу
    сто дронів-камікадзе" is 1100. Anything else there (the report usually
    puts a noun: "сім сотень УДАРІВ дронами-камікадзе") contributes nothing.

    Every value is a FLOOR: "понад чотири тисячі" is more than 4000, and the
    hedge word is not recorded because the GS gives no better figure. That is
    the same trade the direction counts already make, and it beats a NULL that
    leaves a ~100-day hole in an otherwise daily series.
    """
    pattern = (
        rf"{lead}{_SCALE_LEAD}({_SCALE_WORD})"
        rf"(?:[^\S\n]+([\w'ʼ’]+))?[^\S\n]+{noun}"
    )
    for m in re.finditer(pattern, text, re.IGNORECASE):
        mult = _scale_multiplier(m.group(1))
        if mult is None:
            continue
        scale = 1000 if m.group(2).lower().startswith("тисяч") else 100
        addend = _ua_word_to_num(m.group(3)) if m.group(3) else None
        yield m.start(1), round(mult * scale) + (addend or 0)


_KAMI_NOUN = r"дрон(?:ів|ами|ом|и)?[^\S\n]*[\-–—][^\S\n]*кам[іи]кадзе"
_SHELL_NOUN = (
    r"(?:артилерійськ\w+\s+)?обстріл(?:ів|и|ами)?"
    r"(?![\w'ʼ’])"
    r"(?!\s+(?:з|із)\s+(?:реактивних|РСЗВ))"
)
# Plain count: "2723 обстріли".
_SHELL_PLAIN = rf"{_AGG_LEAD}(\d[\d\s]*\d|\d)\s+{_SHELL_NOUN}"
# Verbal count: "1562 рази обстріляв населені пункти" (msg 42958), the form
# the aggregate took through mid-2024 ("4056 разів обстріляли позиції наших
# військ"). Perfective "обстріляв/обстріляли" only: the imperfective
# "5 разів обстрілювали Харків" is a city-level tally, not the day's total.
# And the object must follow the verb directly: the total shells "позиції …
# та населені пункти", while "13 разів обстріляли з артилерії райони" (msg
# 14761) is the Chernihiv/Sumy border tally.
_SHELL_VERB = (
    rf"{_AGG_LEAD}(\d[\d\s]*\d|\d)\s+раз(?:и|ів)?\s+обстріля(?:в|ли)"
    r"\s+(?:позиці|населен)"
)


def _parse_shellings(text: str) -> int | None:
    """Daily shelling total — whichever form states it FIRST.

    For most of 2024 and early 2025 the aggregate was given only in thousands
    ("здійснили близько чотирьох тисяч обстрілів"), and those posts still
    carry exact per-sector counts further down ("здійснив 313 артилерійських
    обстрілів"). Trying the plain form over the whole post first and falling
    back to the scaled one therefore reads a sector figure as the day's total.
    The aggregate paragraph is the one that comes first, so the two forms
    compete by POSITION instead — the same leftmost-wins rule the rest of the
    parser relies on.
    """
    best: tuple[int, int] | None = None
    for pos, value in _scaled_counts(text, _SHELL_NOUN, lead=_AGG_LEAD):
        best = (pos, value)
        break
    for pattern in (_SHELL_PLAIN, _SHELL_VERB):
        for m in re.finditer(pattern, text, re.IGNORECASE):
            tok = _digits(m.group(1))
            if not tok.isdigit():
                continue
            if best is None or m.start(1) < best[0]:
                best = (m.start(1), int(tok))
            break
    return best[1] if best else None


def _prev_day_scope(text: str) -> str:
    """Trim a previous-day wrap-up to the part that is actually about that day.

    Some posts state yesterday's totals and then append a "Від початку цієї
    доби …" block covering the day they were posted on. Both blocks use the
    same wording for the same metrics, so an unanchored search can read the
    running same-day figure as the daily total. When the post carries a
    previous-day marker BEFORE a same-day one, everything from the same-day
    marker on belongs to a different day; drop it. Posts that are wholly
    same-day (the interim reports) are returned unchanged — there the
    same-day block IS the report.
    """
    prev = PREV_DAY_MARKERS.search(text)
    if prev is None:
        return text
    same = SAME_DAY_MARKERS.search(text, prev.end())
    return text[: same.start()] if same else text


def _extract_int(pattern: str, text: str) -> int | None:
    """Simpler: search pattern, return first capture group as int."""
    m = re.search(pattern, text, re.IGNORECASE)
    if m:
        try:
            return int(_digits(m.group(1)))
        except ValueError:
            return None
    return None


def _extract_count(
    text: str,
    digit_re: str | None,
    word_re: str | None = None,
    scan_all: bool = False,
) -> int | None:
    """Extract a count as either a digit (preferred) or a Ukrainian word form.

    `digit_re` must have one capture group with the number string, or be
    None to skip the digit attempt entirely (use when the caller has
    already exhausted digit branches).
    `word_re` must have one capture group with the Ukrainian number word
    (matched against UA_NUM with apostrophe variants normalised).

    `scan_all` keeps trying later `word_re` matches when one captures something
    that isn't a number. Number words are just words, so a permissive pattern
    can match prose ahead of the real count — "противник не полишає спроб
    вибити…" fits <word> <word> <noun> without containing a number, and the
    actual count ("три невдалі штурми") comes later in the same sentence. OFF by
    default and safe ONLY on a window bounded to the anchor's own sentence: on
    the forward-running `count_section` it would scan into the next direction's
    text and read its number instead.
    """
    if digit_re is not None:
        n = _extract_int(digit_re, text)
        if n is not None:
            return n
    if word_re:
        for m in re.finditer(word_re, text, re.IGNORECASE):
            n = _ua_word_to_num(m.group(1))
            if n is not None:
                return n
            if not scan_all:
                return None
    return None


def _ua_word_to_num(word: str) -> int | None:
    """Ukrainian number word \u2192 int. Supports compound forms like '\u0441\u043e\u0440\u043e\u043a
    \u0447\u043e\u0442\u0438\u0440\u0438' (44) by summing tokens. Also drops leading non-number tokens \u2014
    the multi-word NUMWORD regex is a superset of "NN" and "SUBJ NN"
    ("\u043e\u043a\u0443\u043f\u0430\u043d\u0442\u0438 \u0448\u0456\u0441\u0442\u043d\u0430\u0434\u0446\u044f\u0442\u044c"), and the regex engine can't distinguish which
    words are numbers, so we shrink from the left until a numeric token
    appears. Returns None if no numeric tokens survive or any *trailing*
    token isn't a number."""
    word = word.lower().replace("\u02bc", "'").replace("\u2019", "'")
    parts = word.split()
    while parts and UA_NUM.get(parts[0]) is None:
        parts.pop(0)
    if not parts:
        return None
    total = 0
    for p in parts:
        n = UA_NUM.get(p)
        if n is None:
            return None
        total += n
    return total


def _number_sequence(text: str) -> list[int]:
    """Every number in `text`, in reading order, digit or Ukrainian word form.

    Consecutive number words are summed as one value, matching
    `_ua_word_to_num` ("двадцять п'ять" → 45); any other token ends the run,
    so a separator like "13 і восьми" reads as two numbers, not one.
    """
    out: list[int] = []
    run: list[int] = []
    for tok in re.findall(r"\d+|[^\W\d_]+(?:['ʼ’][^\W\d_]+)*", text, re.UNICODE):
        if tok.isdigit():
            if run:
                out.append(sum(run))
                run = []
            out.append(int(tok))
            continue
        n = UA_NUM.get(tok.lower().replace("ʼ", "'").replace("’", "'"))
        if n is not None:
            run.append(n)
        elif run:
            out.append(sum(run))
            run = []
    if run:
        out.append(sum(run))
    return out


def _respective_counts(segment: str, expected: int) -> list[int] | None:
    """Per-direction counts from a "respectively" anchor, or None.

    "На Сіверському та Краматорському напрямках кількість штурмових дій
    окупантів зросла до 13 і восьми **відповідно**" states one total PER
    direction, in the order the names were listed — the inverse of the usual
    paired anchor, where a single figure is shared across both and downstream
    divides it fair-share. Reading it as a shared total charts 6.5 and 6.5
    against a truth of 13 and 8.

    `segment` must run from the end of the anchor to just before "відповідно",
    so trailing prose ("…втратив 73 особи загиблими") can't contribute
    numbers. Returns None unless exactly `expected` numbers are found: a
    partial match means the sentence isn't the shape we think it is, and a
    shared total is the safer reading.
    """
    if expected < 2:
        return None
    nums = _number_sequence(segment)
    return nums if len(nums) == expected else None


def _branch_4_only(text: str) -> int | None:
    """Match the kil_kist family — "[загальна] кількість <X> [вже] <verb>
    [понад] N" — without running any earlier branches.

    Used by the sanity check as a recovery probe: if branch 3 grabbed a
    per-direction "окупанти здійснили N спроб" mini-aggregate, the global
    aggregate is often a kil_kist form that branch 4 would catch cleanly
    if it ran in isolation.
    """
    return _extract_int(
        r"(?:загальна\s+)?кількість\s+"
        r"(?:\w+\s+)?"
        r"(?:атак\s+(?:російського\s+)?агресора|ворожих\s+(?:\w+\s+){0,3}(?:атак|дій)|"
        r"боєзіткнень|бойових\s+зіткнень)"
        r"(?:\s+\w+|,){0,8}\s+"
        r"(?:[ув]же\s+)?"
        r"(?:становить|складає|"
        r"зросла(?:\s+ще\s+на\s+(?:\d+|[\w'ʼ’]+),)?\s+до|"
        r"збільшила(?:сь|ся)\s+(?:[ув]же\s+)?до|досягла|-|"
        r"станом\s+на\s+(?:\w+\s+){0,2}\w+)\s+"
        r"(?:понад\s+)?(\d[\d\s]*\d|\d)",
        text,
    )


def _parse_combat_engagements(
    text: str,
    *,
    skip_branch_1a: bool = False,
    only_branch_4: bool = False,
) -> int | None:
    """Run the combat-engagements branch chain on a markdown-stripped text.

    GSUA only reports enemy actions, so "N бойових зіткнень" / "агресор N
    разів атакував" / "окупанти атакували N разів" / "кількість ... становить
    N" all describe the same metric — just rephrased per slot/period.

    Per-direction sections reuse the same wording as the global aggregate
    for their own mini-summaries (e.g. "На X напрямках з початку доби
    відбулося дев'ять боєзіткнень"). The branches below are ordered so
    that more specific / better-anchored patterns are tried first. Branch
    1a is unanchored and can grab a per-direction "N бойових зіткнень"
    when the global aggregate uses a phrasing only a later branch catches;
    the sanity-check pass detects this case (combat < max direction
    attacks) and calls this function again with skip_branch_1a=True to
    recover the correct global. Passing only_branch_4=True runs only
    branch 4 (the kil_kist patterns) — used by the sanity check as an
    additional recovery probe for posts where branch 3 grabs a
    per-direction "окупанти здійснили N спроб" before branch 4 can
    catch the global "кількість X зросла до N" form.
    """
    if only_branch_4:
        return _branch_4_only(text)
    return (
        # 1a. Daily aggregate, separated form, digit: "N бойових/бойові/
        #     бойове зіткнень". Unanchored — skippable via the parameter.
        (None if skip_branch_1a else
         _extract_int(r"(\d[\d\s]*\d|\d)\s*бойов(?:их|і|е)\s+зіткнен", text))
        # 1b. Daily aggregate, compound form, digit. Anchored on a paragraph
        #     start (line beginning) followed by a day-marker, so per-direction
        #     mid-sentence mini-aggregates don't match.
        or _extract_int(
            r"(?:^|\n)\s*"
            r"(?:Загалом|Вчора|(?:З|Від)\s+початку\s+(?:цієї\s+)?доби),?\s+"
            r"(?:[\w'ʼ’\s,]{0,50}?)"
            r"(?:зафіксовано|відбулося|відбулось)\s+(\d[\d\s]*\d|\d)\s+боєзіткнен",
            text,
        )
        # 1d. Sep-2024 variant: "За сьогодні відбулося N ворожих атак" — this
        #     phrasing appears mid-paragraph rather than at line start, so it
        #     can't share the (?:^|\n) anchor. "За сьогодні" + "ворожих атак"
        #     is specific enough to the global midday aggregate that it
        #     doesn't need anchoring; per-direction prose uses "На X
        #     напрямку" not "За сьогодні".
        or _extract_int(
            r"За\s+сьогодні\s+(?:[\w'ʼ’\s,]{0,30}?)"
            r"відбулося\s+(\d[\d\s]*\d|\d)\s+ворожих\s+атак",
            text,
        )
        # 1c. Daily aggregate, word-form count (rare — msg 24737: "сто бойових
        #     зіткнень"). Same line-start anchoring as 1b.
        or _extract_count(
            text,
            None,
            r"(?:^|\n)\s*"
            r"(?:Загалом|Вчора|(?:З|Від)\s+початку\s+(?:цієї\s+)?доби),?\s+"
            r"(?:[\w'ʼ’\s,]{0,50}?)"
            r"(?:зафіксовано|відбулося|відбулось)\s+([\w'ʼ’]+)\s+"
            r"(?:боєзіткнен|бойов(?:их|і|е)\s+зіткнен)",
        )
        # 2. Midday aggregate: "(агресор|ворог|противник) N раз(ів)
        #    атакував [у бік] позиц… Сил оборони". The "Сил оборони" suffix is
        #    what disambiguates the aggregate from per-direction lines like
        #    "ворог 14 разів атакував позиції наших захисників у районах …".
        #    `позиц\w+` covers all case forms (позиції/позицій), including
        #    the genitive plural "позицій" with terminal ї. "противник" is the
        #    22:00 report's subject under the Dec-2026 ceasefire (msgs 43273,
        #    43280: "противник 99 разів атакував позиції Сил оборони України").
        or _extract_int(
            r"(?:агресор|ворог|противник)\s+(\d[\d\s]*\d|\d)\s+раз(?:ів|и)?\s+"
            r"атакува\w*\s+(?:у\s+бік\s+)?позиц\w+\s+Сил\s+оборони",
            text,
        )
        # 2b. Jun-2024 variant: "З/Від початку доби (російські) загарбники
        #     N разів атакували позиції українських захисників" (msg 15275).
        #     Per-direction lines reuse this exact phrasing inside "На X
        #     напрямку ..." sections, so we anchor on the day-marker at
        #     paragraph start. The [^\w]* gap tolerates markdown noise
        #     ("доби** російські") around the line break.
        or _extract_int(
            r"(?:^|\n)\s*(?:З|Від)\s+початку\s+(?:цієї\s+)?доби[^\w]*"
            r"(?:російські\s+)?загарбник\w*\s+(\d[\d\s]*\d|\d)\s+раз\w*\s+"
            r"атакува\w*\s+позиц\w+\s+українських\s+захисників",
            text,
        )
        # 2c. May-2024 morning variant: "За поточну добу противник провів N
        #     атак[у]" (msg 14638) — different subject ("противник провів")
        #     and noun ("N атак[у]"). Anchored on the day-marker preamble.
        or _extract_int(
            r"(?:За\s+поточну\s+добу|(?:З|Від)\s+початку\s+(?:цієї\s+)?доби)"
            r"\s+противник\s+провів\s+(\d[\d\s]*\d|\d)\s+атак\w*",
            text,
        )
        # 2d. May-2026 midday variant: "Від початку цієї доби окупаційні
        #     війська N разів штурмували позиції наших захисників" (msg
        #     39353). New subject ("окупаційні війська"), verb form
        #     ("штурмували"), and suffix ("наших захисників") that none of
        #     2/2b/2c match. Anchored on the day-marker at paragraph start
        #     because per-direction sections reuse "штурмували"/"наших
        #     захисників" prose ("На X напрямку … N разів штурмували …").
        or _extract_int(
            r"(?:^|\n)\s*(?:З|Від)\s+початку\s+(?:цієї\s+)?доби[^\w]*"
            r"окупаційні\s+війська\s+(\d[\d\s]*\d|\d)\s+раз\w*\s+"
            r"(?:штурмува\w*|атакува\w*)\s+позиц\w+\s+наших\s+захисників",
            text,
        )
        # 3. Midday: "окупанти (атакували|здійснили) N (раз(ів)|спроб)".
        or _extract_int(
            r"окупанти\s+(?:атакували|здійснили)\s+(\d[\d\s]*\d|\d)\s+"
            r"(?:раз(?:ів|и)?|спроб)",
            text,
        )
        # 3b. May-2024 variant: "Поточної доби окупанти здійснили вже N
        #     спроб" (msg 14854). Per-direction lines also use "окупанти
        #     здійснили вже N спроб" inside "На X напрямку…" sections,
        #     and the more common day-marker "З/Від початку доби" overlaps
        #     with per-direction usage (msg 15811: "На Покровському
        #     напрямку … З початку доби окупанти здійснили вже 28 спроб").
        #     So this branch is restricted to the less common "Поточної
        #     доби" preamble that the global-aggregate form uses.
        or _extract_int(
            r"Поточної\s+доби[^.\n]{0,40}?"
            r"окупанти\s+(?:атакували|здійснили)\s+[ув]же\s+"
            r"(\d[\d\s]*\d|\d)\s+(?:раз(?:ів|и)?|спроб)",
            text,
        )
        # 4. Midday: "[загальна] кількість <X> [уже/вже] <verb> [понад] N"
        #    <X> covers every variant the channel has used: ворожих атак /
        #    ворожих <ADJ> дій / атак (рос.) агресора / бойових зіткнень /
        #    боєзіткнень. <verb> is "становить" / "складає" / "зросла до" /
        #    "збільшилась [вже] до" / "досягла" / a bare " - " (dash form,
        #    Jun-2024: "кількість бойових зіткнень на лінії фронту - 51").
        #    The word-fill before <verb> absorbs adverbial phrases like
        #    "уздовж усієї лінії фронту" / "по всій лінії фронту на цей час"
        #    and tolerates commas ("зросла, і складає").
        or _extract_int(
            r"(?:загальна\s+)?кількість\s+"
            # Optional adjective: "сьогоднішніх бойових зіткнень" (msg 17760).
            r"(?:\w+\s+)?"
            r"(?:атак\s+(?:російського\s+)?агресора|ворожих\s+(?:\w+\s+){0,3}(?:атак|дій)|"
            r"боєзіткнень|бойових\s+зіткнень)"
            r"(?:\s+\w+|,){0,8}\s+"
            r"(?:[ув]же\s+)?"
            r"(?:становить|складає|"
            # "зросла до N" plus the May-2024 interjection variant
            # "зросла ще на N, до M" (msg 14961).
            r"зросла(?:\s+ще\s+на\s+(?:\d+|[\w'ʼ’]+),)?\s+до|"
            r"збільшила(?:сь|ся)\s+(?:[ув]же\s+)?до|досягла|-|"
            # Verbless connector: "станом на зараз/цей час/цю хвилину N"
            # (msg 14881). \w+ covers "зараз"; "(?:\w+\s+){0,2}" handles
            # the longer variants like "на цей час" / "на цю хвилину".
            r"станом\s+на\s+(?:\w+\s+){0,2}\w+)\s+"
            r"(?:понад\s+)?(\d[\d\s]*\d|\d)",
            text,
        )
    )


# Spring 2023 gave the day's total as attacks repelled / made, not engagements:
# "…напрямках - відбито 41 атаку", "Протягом минулої доби підрозділи сил
# оборони відбили 19 ворожих атак" — through 11 May 2023, and again 27 May –
# 1 Jun, with "бойових зіткнень" from 12 May. Same quantity under an older
# label: the series runs straight through the switch (11 May: 44 attacks,
# 12 May: 47 engagements), so it is stored as combat_engagements, with
# ATTACKS_NOTE on the row. Only tried when no engagement branch matched.
#
# Per-direction prose uses the same verbs ("На Мар'їнському напрямку … відбили
# 12 атак", "лише в районі Мар'їнки … відбито близько 20"), and so do sector
# sub-totals ("відбили понад 30 ворожих атак на зазначеній ділянці фронту"),
# so a sentence only counts when it carries a whole-day scope marker and none
# that ties it to one direction or place.
_ATTACKS_TOTAL = re.compile(
    r"(?:відбит|відбил|здійснив)\w*\s+(понад\s+|близько\s+|майже\s+)?"
    r"(\d[\d\s]*\d|\d)\s+(?:ворож\w+\s+)?атак",
    re.IGNORECASE | re.UNICODE,
)
_ATTACKS_TOTAL_SCOPE = re.compile(
    r"протягом\s+(?:минулої\s+)?доби|за\s+минулу\s+добу|загалом|основні\s+зусилля",
    re.IGNORECASE | re.UNICODE,
)
_ATTACKS_TOTAL_LOCAL = re.compile(
    r"^(?:На|У|В)\s|напрямку\b|в\s+районі|ділянці\s+фронту",
    re.IGNORECASE | re.UNICODE,
)
ATTACKS_NOTE = "combat_engagements counted from attacks (spring-2023 wording)"
APPROX_NOTE = "approximate (понад / близько / майже)"
# Notes that describe the source's wording rather than a parser correction —
# kept on the row, but not raised as a warning on every parse.
WORDING_NOTES = {ATTACKS_NOTE, APPROX_NOTE}


def _parse_attacks_total(text: str) -> tuple[int, bool] | None:
    """The spring-2023 attacks total → (count, approximate)."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
        sentence = sentence.strip()
        if _ATTACKS_TOTAL_LOCAL.search(sentence) or not _ATTACKS_TOTAL_SCOPE.search(sentence):
            continue
        m = _ATTACKS_TOTAL.search(sentence)
        if m:
            return int(_digits(m.group(2))), m.group(1) is not None
    return None


def parse_summary(text: str, msg: Message) -> DailySummary | None:
    """Parse top-level aggregate numbers from an operational report."""
    if not is_operational_report(text):
        return None

    s = DailySummary()
    s.source = getattr(msg, "source", "telegram")
    s.source_id = str(msg.id)
    s.message_date = msg.date.isoformat()

    # 2024 posts used **Markdown bold** liberally — strip before any regex.
    text = _strip_markdown(text)

    # Try to extract reporting date + snapshot timestamp from the text itself.
    s.date, s.snapshot_at, s.notes = _parse_snapshot(text, msg.date)
    if not s.date:
        s.date = _extract_report_date(text, msg.date)

    # Detect multipart split (header ends with "(1/2)", "(2/2)", "[1/2]",
    # "[2/2]", "(2/3)", ...). Channel uses both round and square brackets,
    # and on at least one occasion (msg 15456) typo'd the separator as a
    # backslash: "(1\2)". Stored on the row so consumers / sanity-check /
    # future code don't need to re-derive it from the text.
    mp = re.search(r"[\(\[](\d+)[/\\](\d+)[\)\]]", text)
    if mp is not None:
        s.part = f"{int(mp.group(1))}/{int(mp.group(2))}"
        # Continuation parts (2/2, 3/3, ...) carry only per-direction
        # breakdowns, no global aggregate. Returning early leaves every
        # metric NULL so branch 1a doesn't greedily grab a per-direction
        # count as if it were a daily total.
        if int(mp.group(1)) > 1:
            return s

    s.combat_engagements = _parse_combat_engagements(text)
    if s.combat_engagements is None and (attacks := _parse_attacks_total(text)):
        s.combat_engagements, approximate = attacks
        notes = [s.notes, ATTACKS_NOTE, APPROX_NOTE if approximate else None]
        s.notes = "; ".join(n for n in notes if n)

    # --- Missile strikes ---
    # "2 ракетних удари" / "ракетних ударів — 2" / "одного ракетного удару".
    # The word branch captures the number word DIRECTLY before "ракетн(ого)
    # удар" — not anchored on "завдав" — so it also survives a doubled-verb typo
    # ("завдавав одного…") and a combined clause ("завдав 51 авіаційного та
    # одного ракетного удару"), where the count sits next to the strike noun
    # even though the verb doesn't. The number word may carry an apostrophe
    # ("п'ять ракетних ударів").
    s.missile_strikes = _extract_count(
        text,
        r"(\d[\d\s]*\d|\d)\s*ракетн(?:их|і|ий|ого|ому)\s*удар",
        r"([\w'ʼ’]+)\s+ракетн(?:их|і|ий|ого|ому)\s*удар",
    )
    if s.missile_strikes is None:
        # Shared-noun coordination — the DOMINANT 2024–2025 form. The strike
        # noun "ударів" is shared with the air-strike count, so "ракетних" has
        # no "удар" beside it: "завдав N ракетних та M авіаційних ударів". The
        # missile count is the number right before "ракетн(их) (та|і|й) <air>
        # авіаційн… удар". Very specific, so no false positives; air_strikes
        # still parses its own "M авіаційних ударів" separately. 2023 joins
        # the two with a comma instead ("3 ракетних, 39 авіаційних ударів",
        # "1 ракетного, 49 авіаційних ударів").
        s.missile_strikes = _extract_count(
            text,
            r"(\d[\d\s]*\d|\d)\s+ракетн(?:их|і|е|ого)(?:\s+(?:та|і|й)\s+|\s*,\s*)"
            r"(?:\d[\d\s]*\d|\d|[\w'ʼ’]+)\s+авіаційн\w*\s*удар",
            r"([\w'ʼ’]+)\s+ракетн(?:их|і|е|ого)(?:\s+(?:та|і|й)\s+|\s*,\s*)"
            r"(?:\d[\d\s]*\d|\d|[\w'ʼ’]+)\s+авіаційн\w*\s*удар",
        )
    # The General Staff often writes the SINGULAR "завдав [одного] ракетного
    # удару" and drops the number word "одного" (2026-08-10 even leaves the
    # tell-tale double space). The singular adjective form (ого/ому/ий/им, not
    # the plural их/і) means exactly one strike, so infer 1 when nothing parsed.
    # Anchored on завдав so a "загроза ракетного удару"-style mention can't trip
    # it. Won't fire on plural phrasings — those carry the count the branches
    # above catch, and "ракетних" isn't in the singular set here.
    if s.missile_strikes is None and re.search(
        r"завдав\w*[^.]{0,40}?ракетн(?:ого|ому|ий|им)\s+удар", text, re.IGNORECASE
    ):
        s.missile_strikes = 1

    # --- Missiles used ---
    # Count of missiles the enemy launched. It always follows a "use" verb —
    # usually застосував/застосувавши/застосуванням, rarely використавши /
    # випустив / задіявши — so BOTH branches anchor on that verb set. The
    # anchor is essential, not cosmetic: the bare noun "N ракет" reappears later
    # in the equipment-loss list ("знешкоджено 13 ракет" = enemy missiles
    # DESTROYED by our forces), and an unanchored digit match grabbed that on
    # days with no launches. Digit ("застосував 31 ракету") and word forms
    # ("застосував три ракети" / instrumental "застосуванням шести ракет", whose
    # number word may carry an apostrophe) are both covered; an optional "понад"
    # sits between verb and count. `ракет(?!н)` keeps it off "N ракетних ударів"
    # — the missile STRIKE count, a separate metric.
    _USE = r"(?:застосу|використ|випуст|задія)\w+\s+(?:понад\s+)?"
    s.missiles_used = _extract_count(
        text,
        _USE + r"(\d[\d\s]*\d|\d)\s*ракет(?!н)",
        _USE + r"([\w'ʼ’]+)\s+ракет(?!н)",
    )
    # Newer GS phrasing splits missiles by type and puts the count next to the
    # TYPE adjective rather than next to "ракет":
    #   "застосував ракети, які заходять на ціль по балістичній траєкторії,
    #    та 44 крилатих/авіаційних ракети ..."
    # Here the count (44) is separated from застосував by the ballistic clause
    # AND from "ракет" by "крилатих/авіаційних", so the adjacent patterns above
    # miss it (the ballistic count itself is given qualitatively, no number).
    # Fall back to a launch-anchored match that tolerates the intervening clause
    # and the type adjective. The крилат/авіаційн qualifier keeps it off the bare
    # "N ракет" in the destroyed-equipment loss line ("знешкоджено 39 ракет").
    # This is a lower bound on total missiles used (ballistic count unstated).
    if s.missiles_used is None:
        s.missiles_used = _extract_count(
            text,
            r"застосу\w+[^.]{0,120}?(\d[\d\s]*\d|\d)\s+(?:крилат|авіаційн)\w*[^.]{0,40}?ракет",
            r"застосу\w+[^.]{0,120}?([\w'ʼ’]+)\s+(?:крилат|авіаційн)\w*[^.]{0,40}?ракет",
        )
    # A third form has no use verb at all: the missile count follows the strike
    # count directly, in the instrumental case —
    #   "завдав одного ракетного удару двома ракетами"          (msg 42005)
    #   "двох ракетних ударів, 42 ракетами"                     (msg 30358)
    #   "ракетного удару однією ракетою"                        (msg 36677)
    # Every branch above anchors on a use verb, so these were read as "no count
    # stated": 66 posts from 2024 on, 14 days left with no figure at all. The
    # strike phrase is the anchor here, and the instrumental ending (-ами/-ою)
    # is what the losses line ("знешкоджено 13 ракет") can never produce.
    if s.missiles_used is None:
        s.missiles_used = _extract_count(
            text,
            r"ракетн\w+\s+удар\w*,?\s+(\d[\d\s]*\d|\d)\s+ракет(?:ами|ою)\b",
            r"ракетн\w+\s+удар\w*,?\s+([\w'ʼ’]+)\s+ракет(?:ами|ою)\b",
        )

    # --- Air strikes ---
    # "86 авіаційних ударів" / "51 авіаційного удару" (genitive sg) and the
    # CONTRACTION "56 авіаударів" / "42 авіаудари" / "61 авіаудар", which the
    # channel used for most of 2024 and still falls back to. Missing the
    # contraction cost 216 of 410 checked 2024 reports their air-strike count
    # — by far the largest single gap in the archive.
    #
    # `авіаційниого` (msg 34389) is a typo in the source, not a form: the
    # `\w*` after the stem absorbs it rather than adding a case to the list.
    #
    # The contraction is read ONLY out of an aggregate paragraph, because
    # unlike the long form it is also how per-direction paragraphs and plain
    # narrative say it ("На Торецькому напрямку противник завдав два
    # авіаудари", "Також ворог завдав три авіаудари" after a settlement list).
    # Unanchored it pulled 80 per-direction counts in as daily totals. The
    # long form keeps its original unanchored patterns as the fallback, so no
    # report that resolved before resolves differently now.
    #
    # A number word with an apostrophe ("дев’ять", msg 43217) gets a branch of
    # its own: `\w+` stops at the apostrophe, captures "дев", and the report
    # stores no count. It is deliberately narrower than the plain word branch
    # it follows, so that no report that resolved before resolves differently:
    # aggregate paragraphs only, and not a line opening with "Також", which in
    # every archived hit (3 posts) continues the sector paragraph above it
    # ("Також ворог завдав п’ять авіаударів у районі Гродівки"). The
    # unanchored fallback keeps `\w+` for the same reason — all 22 archived
    # "п’ять/дев’ять авіаційних ударів" it would newly read are Kursk /
    # North-Slobozhansky sector counts in 16:00 reports.
    _AIR_LONG = r"авіаційн\w*\s*удар"
    _AIR = rf"(?:{_AIR_LONG}|авіаудар)"
    _AGG_LEAD_NO_CONT = _AGG_LEAD.replace(r"(?:^|\n)", r"(?:^|\n)(?!\s*Також)", 1)
    s.air_strikes = _extract_count(
        text,
        rf"{_AGG_LEAD}(\d[\d\s]*\d|\d)\s*{_AIR}",
        rf"{_AGG_LEAD}завдав\s+(\w+)\s+{_AIR}",
    ) or _extract_count(
        text,
        None,
        rf"{_AGG_LEAD_NO_CONT}завдав\s+(\w+['ʼ’]\w+)\s+{_AIR}",
    ) or _extract_count(
        text,
        rf"(\d[\d\s]*\d|\d)\s*{_AIR_LONG}",
        rf"завдав\s+(\w+)\s+{_AIR_LONG}",
    )

    # --- KABs (guided aerial bombs) ---
    # "скинувши 312 КАБ" / "270 керованих авіабомб" / "151 керовану авіабомбу"
    # / "сім керованих бомб". The "авіа(ційн)?" prefix is now optional and
    # accepts the contracted form "авіабомб".
    #
    # The word branch had three holes, all in the capture rather than the
    # anchor. `\w+` stops at the apostrophe in "дев'ять"; a single token can't
    # hold a compound ("сорок дев'ять") or reach a count behind a hedge or a
    # filler ("понад сто", "застосувавши при цьому одну"); and `скинув(?:ши)?`
    # misses the plural "скинули" — the verb stem is `скину`, not `скинув`.
    # Capturing up to three tokens and letting
    # `_ua_word_to_num` shrink from the left — which it already does, for
    # exactly this reason — covers all three without a new branch.
    _BOMB = (
        r"керован(?:их|і|у|ої)\s*(?:авіа(?:ційн(?:их|і|у|ої))?\s*)?бомб"
    )
    s.kabs_dropped = _extract_count(
        text,
        rf"(\d[\d\s]*\d|\d)\s*(?:КАБ|{_BOMB})",
        rf"(?:скину\w*|застосува\w*|задія\w*)\s+"
        rf"((?:[\w'ʼ’]+\s+){{0,2}}[\w'ʼ’]+)\s+{_BOMB}",
    )

    # --- Kamikaze drones ---
    # "4130 ударів дронами-камікадзе"
    # "дронів-камікадзе — 4130"
    # "10221 дрон-камікадзе" (msg 39486, singular nominative — no суфікс)
    # "1 691 удар дроном-камікадзе"        (msg 27666, instrumental singular)
    # "6 184 дрони-камікадзе"              (nominative plural)
    # "51 раз окупанти атакували дронами-камікадзе"
    # "912 ворожих ударів дронами-камікадзе"
    # Accept both ASCII '-' and U+2013 '–' between "дрон" and "камікадзе",
    # spaced or not ("1050 ударів дронами – камікадзе", msg 14986); the
    # suffix is optional because the post sometimes uses bare "дрон". The
    # spelling alternation `кам[іи]кадзе` is not pedantry — msg 42123
    # (2026-09-04) shipped the Russian «камикадзе», and matching only the
    # Ukrainian «камікадзе» dropped that day's 10 816 on the floor.
    #
    # `_COUNT_GAP` replaces the old fixed "(?:ударів\s*)?": the count and the
    # drone noun are separated by a handful of different words depending on
    # phrasing ("удар", "удари", "ударів", "уражень", "атак", "раз", "рази",
    # "ворожих ударів", "раз окупанти атакували"), and enumerating them was
    # what kept missing new wordings. The gap is bounded to three word tokens
    # on ONE line and may not contain a digit, so it can't reach across a
    # sentence into a different number. Safe without an aggregate-paragraph
    # anchor (unlike `shellings`): of 1600 paragraphs that mention камікадзе,
    # only 26 are in a paragraph that also names a напрямок, and all of those
    # are aggregate paragraphs that happen to list directions — the GS never
    # reports drone counts per direction.
    #
    # `_prev_day_scope` is the one guard the looser gap does need. A wrap-up
    # post sometimes appends a "Від початку цієї доби …" block for the day it
    # was posted on, with its own smaller drone figure; msg 14971 reports
    # "понад тисячу дронів-камікадзе" for the report day and "Ще 51 раз
    # окупанти атакували дронами-камікадзе" for today, and without the scope
    # the loose gap happily returns 51 as the daily total.
    #
    # The scaled branch is last, not position-ranked against the digit ones
    # the way `_parse_shellings` does it: a drone count has no per-direction
    # form to be confused with, so the first digit in front of the noun is
    # already the aggregate's, and a post that has both forms (msg 14971) is
    # one `_prev_day_scope` has already cut down to a single day.
    kami_text = _prev_day_scope(text)
    s.kamikaze_drones = (
        _extract_int(
            rf"(\d[\d\s]*\d|\d)[^\S\n]*{_COUNT_GAP}{_KAMI_NOUN}",
            kami_text,
        )
        or _extract_int(
            rf"{_KAMI_NOUN}\s*[\-–—:]\s*(\d[\d\s]*\d|\d)",
            kami_text,
        )
        or next((v for _, v in _scaled_counts(kami_text, _KAMI_NOUN)), None)
    )

    # --- Shellings (all types: tube artillery, mortars, MLRS) ---
    # NOT artillery-only: the GS reports a bare "обстріл"
    # count and says "зі ствольної артилерії" when it means tube artillery
    # specifically. `mlrs_shellings` below is a PART of this number.
    #
    # Forms covered:
    #   "2315 обстрілів"                 (genitive plural, ≥5)
    #   "3 обстріли"                     (nominative plural, 2-4)
    #   "1541 обстріл"                   (msg 38468 — nominative singular)
    #   "5062 артилерійських обстрілів"  (adjective between count and noun)
    #   "понад чотири тисячі обстрілів"  (count given only in thousands)
    # The negative lookahead keeps verbal forms like "обстрілювали" from
    # matching the bare stem. See `_parse_shellings` for why the last two
    # forms compete by position rather than in sequence.
    s.shellings = _parse_shellings(text)

    # --- MLRS ---
    # A SUBSET of `shellings`, always phrased as "<total> обстрілів,
    # <connector> <mlrs> — з/із РСЗВ | реактивних систем":
    #   "у тому числі 8 — з РСЗВ"
    #   "зокрема 42 – із застосуванням реактивних систем"
    #   "із яких 45 обстрілів відбулися з реактивних систем" (msg 39635 —
    #    noun + verb between the count and the anchor)
    #   "зокрема чотири - із реактивних систем"       (word sub-count)
    #
    # Two things keep `_parse_mlrs` off what the old pattern read instead:
    #
    #  * the "з/із" preposition is REQUIRED by the anchor. Without it it also
    #    hit the equipment-loss list — "39 артилерійських систем, одну РСЗВ"
    #    (one MLRS destroyed) stored 39 as the day's MLRS shelling count.
    #  * the count is taken from the token NEAREST the anchor, so the
    #    shellings total that opens the sentence can't win over a word-form
    #    sub-count: "155 обстрілів, шість із яких – із реактивних систем"
    #    used to store 155 — every shelling counted as an MLRS one.
    #
    # The second case was largely invisible before 2026-09: totals big enough
    # to be written "4 979" hit the U+202F hole in `_digits` and got discarded
    # by accident. Closing that hole made it visible, and ~170 stored rows
    # turn out to be wrong this way.
    s.mlrs_shellings = _parse_mlrs(text)

    s.targets_destroyed = _count_targets_destroyed(text)

    return s


# The "з/із" preposition is deliberately part of the anchor — see the comment
# at the `mlrs_shellings` assignment for what it keeps this pattern away from.
_MLRS_ANCHOR = re.compile(
    r"(?:з|із)\s+(?:застосуванням\s+)?(?:РСЗВ|реактивних\s*систем)",
    re.IGNORECASE,
)
# One token: a number (digit groups may be space-separated) or a word.
_TOKEN = re.compile(r"\d[\d\s]*\d|\d|[\w'ʼ’]+")
# How many tokens back from the anchor to look for the count. Five covers the
# longest real connector ("шість із яких –", "три одиниці з яких") without
# reaching into the previous clause.
_MLRS_LOOKBACK = 5


def _parse_mlrs(text: str) -> int | None:
    """MLRS shellings — the count NEAREST to the anchor, digit or word form.

    "Nearest wins" is the whole rule, and it is what the two-pattern version
    of this got wrong. The figure is a SUBSET of the shellings total and the
    sentence always puts the total first:

        "здійснив 155 обстрілів, шість із яких – із реактивних систем"
                   ^total                 ^mlrs

    A digit-first pattern reads 155 (every shelling an MLRS one); a word
    pattern anchored on the left captures the connector ("зокрема") instead of
    the number. Walking backwards from the anchor gets both this shape and
    "110 — із застосуванням реактивних систем", where the nearest count IS the
    digit, with one rule instead of two.

    Consecutive number words are taken as one value ("сорок чотири" → 44) via
    `_ua_word_to_num`. Scanning stops at the sentence start so a count can't be
    borrowed from the clause before.
    """
    for anchor in _MLRS_ANCHOR.finditer(text):
        head = text[: anchor.start()]
        # Don't cross a sentence/paragraph boundary.
        head = re.split(r"[.!?\n]", head)[-1]
        toks = _TOKEN.findall(head)[-_MLRS_LOOKBACK:]
        while toks:
            tok = toks[-1]
            if _digits(tok).isdigit():
                return int(_digits(tok))
            if _ua_word_to_num(tok) is not None:
                # Absorb a compound run to the left ("сорок чотири").
                run = [tok]
                while len(run) < len(toks) and _ua_word_to_num(
                    toks[-len(run) - 1]
                ) is not None:
                    run.insert(0, toks[-len(run) - 1])
                return _ua_word_to_num(" ".join(run))
            toks.pop()
    return None


# An enemy noun in the subject slot — directly before the verb, no word
# between. The gap matters: "по районах зосередження … ОВТ противника І
# уразили два мости" is ours, with "противника" as the previous clause's
# OBJECT, and one token of slack would reject it.
_ENEMY_STRIKE = re.compile(
    r"(?:терорист|окупант|загарбник|ворог|противник|агресор|росіян)\w*\s+$",
    re.IGNORECASE,
)
# Air defence. "захисники неба уразили 24 «шахеди»" counts drones shot down,
# not ground targets hit — a different series that must not land in this one.
_AIR_DEFENCE = re.compile(
    r"(?:захисник\w*\s+неба|сил\w*\s+ППО|протиповітрян\w*)\s+$", re.IGNORECASE
)
# Guided bombs as the instrument. Ukraine's combined tally never lists a KAB —
# only Russia drops them — so a clause that names one is describing a strike
# on a Ukrainian town ("Вовчанські Хутори уразили двома керованими
# авіаційними бомбами"), which has no subject noun to catch it by.
_KAB_INSTRUMENT = re.compile(
    r"КАБ|керован\w*\s*(?:авіа\w*\s*)?бомб", re.IGNORECASE
)


def _not_our_strike(text: str, m: "re.Match[str]") -> bool:
    """True when this "уразили" clause is not the UA combined-targets tally.

    Each test is precise rather than broad, and measured over the whole
    archive: across 871 posts carrying the verb, the three together reject
    exactly the four clauses that are somebody else's and nothing more.
    """
    lead = text[max(0, m.start() - 60):m.start()]
    return bool(
        _ENEMY_STRIKE.search(lead)
        or _AIR_DEFENCE.search(lead)
        or _KAB_INSTRUMENT.search(m.group(1))
    )


def _count_targets_destroyed(text: str) -> int | None:
    """Total targets the report credits to Ukrainian forces that day — the
    combined "aviation + missile troops + artillery" tally in
    "За минулу добу … Сили оборони уразили N районів …, M систем та ще один
    об'єкт." Sums the count in every listed item; an item with no explicit
    number is an implicit singular (e.g. "склад боєприпасів") and counts as 1.
    This mirrors the "UA combined" series some public dashboards publish from
    these reports; it is *targets destroyed*, not a count of strikes/sorties,
    and aviation can't be separated from missiles/artillery here.

    Returns None when the report has no "уразили" clause.

    "уразили" on its own does not mean the clause is ours. The verb is also
    how the report describes the ENEMY hitting a Ukrainian town, and how it
    reports air defence shooting drones down — a different tally entirely. The
    first match in the post is therefore not automatically the right one;
    `_not_our_strike` skips the ones that belong to someone else.
    """
    seg = None
    for m in re.finditer(r"уразил\w*([^.]*)", text):
        if _not_our_strike(text, m):
            continue
        seg = m.group(1).replace("’", "'").replace("ʼ", "'")
        break
    if seg is None:
        return None
    total = 0
    counted = False
    # The clause is a list of "[N] <target-noun>" items joined by commas and
    # та/і/й. Split on those and sum each item's numbers (a dropped comma can
    # put two counts in one item). A numberless item is a single implicit target
    # ("склад боєприпасів") and counts as one — EXCEPT a "район зосередження X,
    # Y і Z" area lists its CONTENTS with those same connectors, so the split
    # yields bare content fragments (weapons/equipment/personnel) that aren't
    # separate targets; `_TARGET_CONTENTS` skips those so they score zero.
    for item in re.split(r",|\s+та\s+|\s+і\s+|\s+й\s+", seg):
        item = item.strip()
        if not re.search(r"[а-яіїєґ]", item, re.IGNORECASE):
            continue  # blank / punctuation-only fragment
        nums = [
            int(tok) if tok.isdigit() else UA_NUM[tok]
            for tok in re.findall(r"\d+|[\w'ʼ’]+", item)
            if tok.isdigit() or tok in UA_NUM
        ]
        if nums:
            total += sum(nums)
            counted = True
        elif not _TARGET_CONTENTS.match(item):
            total += 1
            counted = True
    return total if counted else None


# Genitive content fragments that trail "район зосередження …" (weapons,
# equipment, personnel) — never a separate target, so a numberless item that is
# one scores zero. Numbered items and other numberless targets still count.
_TARGET_CONTENTS = re.compile(
    r"^(?:військов\w+\s+)?(?:озброєнн|техніки|живої\s+сили|овт|крім\s+того)",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Date extraction from Ukrainian text
# ---------------------------------------------------------------------------

UA_MONTHS = {
    "січня": 1, "лютого": 2, "березня": 3, "квітня": 4,
    "травня": 5, "червня": 6, "липня": 7, "серпня": 8,
    "вересня": 9, "жовтня": 10, "листопада": 11, "грудня": 12,
}

# Ukrainian word-form numbers. 1–10 cover essentially all per-direction
# counts and the small daily missile-strike totals; 11–100 are added so the
# (rare) word-form daily aggregate can be parsed too — e.g. msg 24737:
# "відбулося сто бойових зіткнень". Apostrophes are normalised to ' before
# lookup, so curly/Cyrillic forms work too.
UA_NUM = {
    "одного": 1, "одну": 1, "одне": 1, "одна": 1, "один": 1, "однієї": 1,
    "двох": 2, "два": 2, "дві": 2, "двічі": 2,
    "трьох": 3, "три": 3, "тричі": 3,
    "чотирьох": 4, "чотири": 4,
    "п'яти": 5, "п'ять": 5,
    "шести": 6, "шість": 6,
    "семи": 7, "сім": 7,
    "восьми": 8, "вісім": 8,
    "дев'яти": 9, "дев'ять": 9,
    "десяти": 10, "десять": 10,
    "одинадцять": 11, "дванадцять": 12, "тринадцять": 13, "чотирнадцять": 14,
    "п'ятнадцять": 15, "шістнадцять": 16, "сімнадцять": 17, "вісімнадцять": 18,
    "дев'ятнадцять": 19, "двадцять": 20, "тридцять": 30, "сорок": 40,
    "п'ятдесят": 50, "шістдесят": 60, "сімдесят": 70, "вісімдесят": 80,
    "дев'яносто": 90, "сто": 100,
    # Oblique "ста" ("близько ста — із реактивних систем", msg 30035): without
    # it that sub-count reads as no number at all and the MLRS scan falls
    # through to a later, unrelated sentence.
    "ста": 100,
    # Instrumental — "одного ракетного удару двома ракетами" (msg 42005),
    # "…удару однією ракетою" (msg 33366). The only construction that uses it
    # is the missile count glued to the strike count; see missiles_used.
    "однією": 1, "одним": 1, "двома": 2, "трьома": 3, "чотирма": 4,
    "п'ятьма": 5, "п'ятьома": 5, "шістьма": 6, "шістьома": 6,
    "сімома": 7, "сьома": 7, "вісьмома": 8, "вісьма": 8,
    "дев'ятьма": 9, "дев'ятьома": 9, "десятьма": 10, "десятьома": 10,
}

# "N of M" constructions, where one sentence carries BOTH the direction's
# total and the part of it still in progress. The ongoing regex further down
# reads a number that sits before "трива", which in these sentences is the
# wrong one — msg 15376 stored Pokrovsk ongoing=31 for "З 31 атаки ворога 12
# іще тривають", i.e. the total, not the twelve still running.
#
# Three shapes, and the preposition tells them apart:
#   А. "З 31 атаки ворога 12 іще тривають"      → total 31, ongoing 12
#   B. "Дві з трьох атак тривають"              → total 3,  ongoing 2
#   C. "Шість із семи атак ВІДБИЛИ …, триває ще одне боєзіткнення"
#                                               → total 7,  ongoing 1
# C is B with a repel verb in the middle: the leading figure is then the part
# already repelled, and the ongoing count is whatever follows "триває ще".
# A real number token — digits or a known Ukrainian number word — NOT "any
# word". The slots here sit at a lazy distance from their anchor, so a
# permissive token matches the first word it reaches: "З 31 атаки ворога 12 іще
# тривають" captured "ворога" as the ongoing figure. Apostrophes in the number
# words are matched in all three variants the channel uses.
_NUM_WORDS_ALT = "|".join(
    re.escape(w).replace("'", "['ʼ’]")
    for w in sorted(UA_NUM, key=len, reverse=True)
)
_NUM_ANY = r"(?:\d[\d\s]*\d|\d|" + _NUM_WORDS_ALT + r")"
_OF_NOUN = r"(?:атак|штурм|спроб|боєзіткнен|зіткнен|бо[ії]в)\w*"

# B/C: <n> з <n> <noun> … трива
_OF_LEADING = re.compile(
    r"\b(" + _NUM_ANY + r")\s+і?з\s+(" + _NUM_ANY + r")\s+" + _OF_NOUN
    + r"([^.;]{0,40}?)трива",
    re.IGNORECASE | re.UNICODE,
)
# А: з <n> <noun> … <n> … трива, with no figure before the preposition
_OF_TRAILING = re.compile(
    r"(?<![\w’ʼ'])[Зз]\s+(" + _NUM_ANY + r")\s+" + _OF_NOUN
    + r"[^.;]{0,40}?\b(" + _NUM_ANY + r")\b[^.;]{0,20}?трива",
    re.IGNORECASE | re.UNICODE,
)
# C's tail, and the standalone "…, триває ще два боєзіткнення"
# The optional word absorbs an adjective in the noun phrase: the channel
# writes both "триває ще два боєзіткнення" and "триває ще одне БОЙОВЕ зіткнення".
_ONGOING_AFTER = re.compile(
    r"трива\w*\s+(?:ще\s+)?(" + _NUM_ANY + r")\s+(?:[\w'ʼ’]+\s+)?" + _OF_NOUN,
    re.IGNORECASE | re.UNICODE,
)
# "Одна з цих спроб триває" / "Наразі тривають дев’ять з них" — the total is a
# back-reference to a figure already stated, so only the ongoing count is here.
# Both word orders, because the channel writes the verb on either side.
_OF_THESE = re.compile(
    r"\b(" + _NUM_ANY + r")\s+і?з\s+(?:цих|тих|них|цієї|яких)\s+" + _OF_NOUN
    + r"[^.;]{0,30}?трива"
    r"|трива\w*\s+(?:ще\s+)?(" + _NUM_ANY + r")\s+і?з\s+(?:цих|тих|них|яких)",
    re.IGNORECASE | re.UNICODE,
)
_REPELLED = re.compile(r"відбил|відбито|відбив|зупинил", re.IGNORECASE | re.UNICODE)


def _of_construction(sentence: str) -> tuple[int | None, int | None]:
    """(total, ongoing) from an "N of M" sentence; (None, None) if it isn't one.

    Either element can be None on its own — "Одна з цих спроб триває" states
    the ongoing count against a total the reader is expected to carry over
    from the previous sentence.
    """
    m = _OF_THESE.search(sentence)
    if m:
        return None, _to_num(m.group(1) or m.group(2))

    m = _OF_LEADING.search(sentence)
    if m:
        lead, total, middle = m.group(1), m.group(2), m.group(3)
        lead_n = _to_num(lead)
        total_n = _to_num(total)
        if lead_n is None or total_n is None:
            return None, None
        if _REPELLED.search(middle):
            # Shape C: the leading figure is the part already repelled, so the
            # ongoing count is whatever follows "трива". When the report only
            # says fighting continues without a figure ("Дві з восьми атак
            # відбито – тривають бої"), ongoing stays None: the remainder is an
            # inference, and the total is the fact.
            after = _ONGOING_AFTER.search(sentence)
            return total_n, (_to_num(after.group(1)) if after else None)
        return total_n, lead_n

    m = _OF_TRAILING.search(sentence)
    if m:
        total_n, ongoing_n = _to_num(m.group(1)), _to_num(m.group(2))
        if total_n is not None and ongoing_n is not None:
            return total_n, ongoing_n
    return None, None


def _to_num(token: str) -> int | None:
    """A digit run or a Ukrainian number word → int; None for anything else."""
    token = token.strip()
    if re.fullmatch(r"\d[\d\s]*\d|\d", token):
        return int(re.sub(r"\s", "", token))
    return _ua_word_to_num(token)


def _extract_report_date(text: str, msg_date: datetime) -> str:
    """Fallback date extraction for posts without a parseable 'станом на' header."""
    # Pattern: "за 6 травня" — already states the content day, no shift.
    m = re.search(r"за\s+(\d{1,2})\s+(\w+)", text, re.IGNORECASE)
    if m:
        day, month_str = int(m.group(1)), m.group(2).lower()
        month = UA_MONTHS.get(month_str)
        if month:
            year = msg_date.year
            return f"{year}-{month:02d}-{day:02d}"

    # Pattern: "22:00 06.05.2026"
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", text)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return f"{year}-{month:02d}-{day:02d}"

    # Fallback
    return msg_date.strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# Per-direction parsing
# ---------------------------------------------------------------------------

# Canonical direction names (Ukrainian → English label).
DIRECTION_NAMES = {
    # Key patterns in the posts → normalized English name
    "харківськ": "Kharkiv",
    "куп'янськ": "Kupiansk",  # apostrophe variants normalised before lookup
    "лиманськ": "Lyman",
    "сіверськ": "Siversk",
    "слов'янськ": "Sloviansk",
    "краматорськ": "Kramatorsk",
    "торецьк": "Toretsk",
    "покровськ": "Pokrovsk",
    "курахівськ": "Kurakhove",
    "костянтинівськ": "Kostiantynivka",
    "олександрівськ": "Oleksandrivka",
    "новопавлівськ": "Novopavlivka",
    "времівськ": "Vremivka",
    "гуляйпільськ": "Huliaipole",
    "оріхівськ": "Orikhiv",
    "придніпровськ": "Prydniprovske",
    "запорізьк": "Zaporizhzhia",
    "херсонськ": "Kherson",
    "волинськ": "Volyn",
    "поліськ": "Polissia",
    "сумськ": "Sumy",
    "курськ": "Kursk",
    "слобожанськ": "Slobozhanshchyna",
    "південнослобожанськ": "S-Slobozhanshchyna",
    "північнослобожанськ": "N-Slobozhanshchyna",
    "донецьк": "Donetsk",
    "чернігівськ": "Chernihiv",
    "шахтарськ": "Shakhtarsk",
    # Spring-2023 – Feb-2024 sectors, retired before the Telegram archive
    # starts; only the Facebook / kmu.gov.ua backfill has them.
    "бахмутськ": "Bakhmut",
    "авдіївськ": "Avdiivka",
    "мар'їнськ": "Marinka",
    "мелітопольськ": "Melitopol",  # Sept 2023, the Ukrainian offensive's section
    "слобажанськ": "Slobozhanshchyna",  # typo, 06:00 11.05.2024
}


# DIRECTION_NAMES matching order: longest key first so more-specific keys
# beat shorter substrings. Slobozhanshchyna is subdivided by the General
# Staff into `північнослобожанськ` / `південнослобожанськ` — both contain
# `слобожанськ` as a substring, so iterating in dict-insertion order lets
# the generic key win, collapsing the three sectors into one bucket. This
# list is small, so re-sorting on every lookup is fine; if it ever grows
# to hundreds of entries, cache it at module load.
_DIRECTION_NAMES_BY_LEN = sorted(DIRECTION_NAMES.items(), key=lambda kv: -len(kv[0]))


def _normalize_direction(raw: str) -> str:
    """Map a Ukrainian direction mention to its English label.

    Apostrophe variants (U+02BC ʼ, U+2019 ’) are normalised to ASCII '.
    Interior hyphens and dashes are stripped so hyphenated headers like
    "Північно-Слобожанському" / "Південно–Слобожанському" match the flat
    DIRECTION_NAMES keys (`північнослобожанськ`, `південнослобожанськ`).
    Longest-key-first ensures those N-/S- prefixed variants win against
    the parent key (see `_DIRECTION_NAMES_BY_LEN` above).
    """
    lower = (raw.lower()
             .replace("ʼ", "'").replace("’", "'")
             .replace("-", "").replace("–", "").replace("—", ""))
    for pattern, label in _DIRECTION_NAMES_BY_LEN:
        if pattern in lower:
            return label
    return raw.strip().title()


# Words captured by the direction regex that are NOT actually direction names —
# they come from prose like "На цьому напрямку…" / "На інших напрямках…".
DIRECTION_STOP_WORDS = {
    "цьому", "цих", "інших", "іншому", "цьом", "окремих",
    "даному", "визначених",  # "На даному напрямку" / "На визначених напрямках"
    "зазначеному",  # "На зазначеному напрямку"
    "найгарячіших",  # "На найгарячіших напрямках"
    "різних",  # "у різних напрямках"
    # Bare compass direction in prose like "БпЛА...на північному напрямку"
    # (drone flight direction), e.g. msg 15171. Note: if the 2022-era
    # "Northern Front" ever appears in older scrapes it'll need a different
    # disambiguator (bold-header context), not a stop-word removal.
    "північному",
    # Same in 2023/24 prose: an Air Force kill "на східному / південному
    # напрямку", a deserter who "вибув у невідомому напрямку", and a one-off
    # narrative mention of the 2022-era "Сватівсько-Кремінському" axis.
    "східному", "південному", "невідомому", "сватівсько-кремінському",
}


# Guard for the position-free word-number branches below: the anchor sentence
# must actually be about assaults before a bare "двічі" / "один раз" in it may
# be read as an attack count. Without this, an adverbial number attached to a
# strike/shelling clause ("двічі застосував РСЗВ") would be mistaken for one.
# `намага` is included because the channel's no-noun phrasing for an assault
# attempt is "намагався покращити свої позиції".
_ATTACK_CONTEXT = re.compile(
    r"штурм|атак|наступальн|боєзіткн|просун|вклин|намага",
    re.IGNORECASE | re.UNICODE,
)

# Unnumbered singular assault: the report states an assault happened without
# writing "один"/"одну" ("ворог здійснив атаку у бік Тернового", "загарбники
# штурмували в бік Юрківки", "зупинили спробу противника просунутися"). Read
# as 1 — a floor, not a certainty: when such a sentence lists several
# settlements the real count may be higher, but the report gives no number and
# 1 is far closer than the NULL these rows carried before. Every alternative pins a verb to a singular accusative object or
# to a "в бік / в районі" target clause, so plural forms ("відбили атаки",
# "зупинили штурми") and the ongoing-only phrasings can't match. The `(?<!не )`
# lookbehind keeps the negated variants out ("атакувальних дій не проводили") —
# those the no-activity sentinel above doesn't always cover. The "продовжує"
# ones keep out "противник продовжує атакувати позиції сил оборони" (spring
# 2023): ongoing pressure on a whole sector, which says nothing about how many.
_SINGLE_ASSAULT = re.compile(
    r"(?<!не )(?:здійсн|провод|провів|провел)\w*\s+"
    r"(?:одну\s+)?(?:атаку\b|штурм\b|штурмову\s+дію|наступальну\s+дію)"
    r"|(?<!не )(?:зупин|відбил|відбив|відбито)\w*\s+"
    r"(?:ворожий\s+)?(?:атаку\b|штурм\b|спробу\b)"
    r"|(?<!не )(?:штурмува|атакува)\w*\s+(?:в|у)\s+(?:бік|районі|напрямку)"
    r"|(?<!не )(?<!продовжує )(?<!продовжують )атакува\w*\s+позиц",
    re.IGNORECASE | re.UNICODE,
)


# Front-wide scope markers. A figure in a sentence carrying one of these is a
# whole-front total, never a per-direction count — "Від початку доби на фронтах
# російсько-української війни відбулося 84 бойові зіткнення, із них половина –
# на Курахівському та Покровському напрямках" (msg 15068) named two directions
# and handed each of them all 84.
#
# Deliberately NOT including "Загалом": the channel opens per-direction lines
# with it too ("Загалом 38 атак відбито на Покровському напрямку"), so it says
# nothing about scope. These four say "the whole front" and nothing else does.
_FRONT_WIDE = re.compile(
    # front-wide scope: the figure covers the whole line of contact
    r"на\s+фронт|лінії\s+фронту|ділянках\s+фронту|загальної\s+суми"
    # partitive: the figure is stated, then the directions are named as holding
    # PART of it — "…44 бойові зіткнення, НАЙБІЛЬШЕ – на Покровському,
    # Краматорському і Курахівському напрямках" (msg 14714) gave all three 44,
    # "…де провів МАЙЖЕ ПОЛОВИНУ від усіх атак" (msg 19290) gave both the 131.
    # Either way the number named is not this direction's count.
    r"|найбільше\s*[–—-]|більшість|половин|відсотк|третин"
    # spring-2023 opener: "Противник зосереджує основні зусилля на … Лиманському,
    # Бахмутському та Мар'їнському напрямках, де … відбили близько 60 атак" —
    # names the main directions and gives the whole day's total.
    # Plural "напрямках" only: 2024 opens a single direction's own paragraph
    # the same way ("Основні зусилля ворог концентрує на Покровському
    # напрямку, тут … 55 разів"), and that 55 is Pokrovsk's.
    r"|основні\s+зусилля[^.]*напрямках",
    re.IGNORECASE | re.UNICODE,
)

# Sentences that report the ABSENCE of assaults. Broader than the no-activity
# sentinel inside parse_directions, which only has to be right about the couple
# of phrasings that would otherwise let a neighbouring aggregate bleed in; this
# one has to be right about every way the channel says "nothing happened here",
# because a miss shows up as a false "parser gap" warning. Kept as a separate
# constant for exactly that reason — the two have different jobs and different
# costs of being wrong.
# Any number, digit or Ukrainian word form. Built from UA_NUM so a word added
# there is automatically recognised here.
_HAS_NUMBER = re.compile(
    r"\d|\b(?:" + "|".join(sorted(UA_NUM, key=len, reverse=True)) + r")\b",
    re.IGNORECASE | re.UNICODE,
)

_NO_ASSAULT = re.compile(
    r"не\s+(?:відзнач|проводив|проводили|проявляв|проявляли|намагав|намагали|"
    r"виявл|фіксув|зафіксов|вів|вели|атакував|штурмував|здійснював|здійснювали|"
    r"робив|робили|спостеріга)|"
    r"(?:без|жодн\w+)\s+(?:штурмов|атак|наступальн|спроб)|"
    r"минулося|не\s+було|активності\s+ворога\s+не|не\s+фіксувалося",
    re.IGNORECASE | re.UNICODE,
)


def parse_directions(text: str, msg: Message, report_date: str) -> list[DirectionEntry]:
    """Extract per-direction engagement counts.

    The GS posts typically say things like:
      "На Покровському напрямку відбито 29 штурмових дій"
      "На Лиманському напрямку ворог здійснив 17 атак"
      "На Краматорському та Оріхівському напрямках ворог активних дій не проводив"
      "На Північно-Слобожанському і Курському напрямках відбулося три боєзіткнення"
    """
    text = _strip_markdown(text)
    entries = []

    # Direction headers may list up to three names, paired with "та"/"і"/"й"
    # at the end and (since Jun-2024, msg 15366) comma-separated in the
    # middle: "на Краматорському, Времівському та Оріхівському напрямках".
    # Endings are open-ended (lots of case variants) — we match anything
    # word-ish ending in a Cyrillic adjective ending common to direction
    # names. Allow ASCII '-' as well as en-dash U+2013 and em-dash U+2014
    # inside the name (e.g. "Північно–Слобожанському" uses U+2013).
    _DIR_STEM = r"[\w'ʼ’\-–—]+(?:ому|ій|их|ому|ім)"
    direction_pattern = re.compile(
        r"(?:На|У|В)\s+"
        r"(" + _DIR_STEM + r")"
        r"(?:,\s+(" + _DIR_STEM + r"))?"
        r"(?:\s+(?:та|і|й)\s+(" + _DIR_STEM + r"))?"
        r"\s+напрямк(?:у|ах|и)",
        re.IGNORECASE | re.UNICODE,
    )

    matches = list(direction_pattern.finditer(text))
    seen = set()

    for i, match in enumerate(matches):
        start = match.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else min(start + 600, len(text))
        section = text[start:end]

        # Count-extraction sub-section extended backwards to the start of the
        # sentence containing the anchor. Some reports lead with the number
        # and put the direction last (2026-06-30: "Усього 25 атак здійснив
        # ворог на Покровському напрямку"), so a forward-only slice misses
        # the count. Cap the backwards range at the previous direction's
        # anchor end so its number can't leak into this direction.
        prev_end = matches[i - 1].end() if i > 0 else 0
        last_period = text.rfind(".", prev_end, start)
        if last_period != -1:
            count_start = last_period + 1
        else:
            # No sentence boundary between the previous anchor and this one —
            # upstream occasionally drops the terminating period, which would
            # let the backward extension swallow the PREVIOUS direction's whole
            # clause (msg 33053: "…зупинили 13 ворожих атак [no period] На
            # Гуляйпільському напрямку … зупинили 21 спробу" — the neighbour's
            # 13 would win over Huliaipole's own 21). The leading/inverted count
            # ("[N] атак здійснив ворог на X напрямку") sits < ~80 chars before
            # the anchor, so cap the backward reach there.
            count_start = max(prev_end, start - 80)
        # …and never across a line break, for the same reason the forward cap
        # stops at one: paragraphs are newline-delimited, and a leading count
        # always shares its line with the anchor ("Усього 25 атак здійснив
        # ворог на Покровському напрямку"). Without this the reach can cross
        # into the header, whose date supplies stray digits — msg 14669's
        # "станом на 16.30 15.05.2024" has no closing period, so the search for
        # the previous sentence end lands inside the date.
        line_start = text.rfind("\n", prev_end, start)
        if line_start != -1:
            count_start = max(count_start, line_start + 1)
        count_section = text[count_start:end]

        # Does the anchor OPEN its own sentence, or sit inside prose?
        #
        # A sentence-opening anchor introduces the paragraph that follows, so
        # reading forward to the next anchor is right: the count often lands in
        # a later clause of the same paragraph.
        #
        # A mid-sentence anchor is narrative — the 2024-era reports opened with
        # a "where it's hottest" paragraph naming a few sectors before the
        # per-direction breakdown. Reading forward from there walks into the
        # global aggregate line and attributes the whole front's total to
        # whichever directions the prose happened to mention: msg 14644 gave
        # Kharkiv, Kramatorsk and Pokrovsk 73 each from "З початку поточної
        # доби відбулося 73 бойових зіткнення" two paragraphs later; msg 15416
        # gave Pokrovsk and Kurakhove 48 from "загальної суми у 48 бойових
        # зіткнень по всій лінії фронту".
        #
        # So a mid-sentence anchor may only take a count from its OWN sentence.
        # That keeps the inverted register working — "Усього 38 атак відбито на
        # Покровському напрямку" and "Крім того, на Харківському напрямку …
        # шість атак" are both mid-sentence with the count right there — while
        # cutting the reach that produced the false attributions.
        prev_text = text[max(0, start - 200):start]
        opens_sentence = bool(re.search(r"(^|[.!?]\s|\n)\s*$", prev_text))

        # A tighter window: just the sentence the anchor sits in (start of that
        # sentence → first period after the anchor). The permissive number-first
        # fallbacks below run on THIS, not the full `count_section`, because
        # `count_section` runs forward to the next matched direction and, when a
        # neighbouring direction is written in a word order the anchor regex
        # doesn't catch (e.g. "На Південно-Слобожанському наразі триває одна
        # атака ворога в напрямку …"), it bleeds that neighbour's ongoing-attack
        # count into this direction. Restricting to the anchor's own sentence
        # keeps the leading/inverted count (which is in the same sentence as the
        # anchor) while excluding the bled-in neighbour text.
        # Capped at the next direction as well as at the next period: upstream
        # sometimes omits the terminating period, and without the cap the
        # "anchor's own sentence" runs straight into the following direction's
        # clause and reads its count. msg 40380: "На Олександрівському напрямку
        # наступальних дій ворога на цей час не зафіксовано" — no period — "На
        # Гуляйпільському напрямку … чотири ворожих атаки", which handed
        # Oleksandrivka a 4 on a day it wasn't attacked at all.
        #
        # The cap skips anchors whose only names are stop words: "загалом на
        # даному напрямку відбулось чотири боєзіткнення" is a second clause
        # about the CURRENT direction, and capping there would cut this
        # sentence off before its own count (msg 34202 and friends).
        next_real = min(start + 600, len(text))
        for later in matches[i + 1:]:
            if any(r and r.lower() not in DIRECTION_STOP_WORDS for r in later.groups()):
                next_real = later.start()
                break
        anchor_period = text.find(".", match.end())
        anchor_end = (
            next_real if anchor_period == -1 else min(anchor_period + 1, next_real)
        )
        anchor_sentence = text[count_start:anchor_end]

        # The window the primary count hunt is allowed to use. Same as
        # `count_section` for an anchor that opens its sentence; the anchor's
        # own sentence when it doesn't. `count_section` itself stays wide —
        # the "Загалом" total-override below is deliberately allowed to look
        # past the anchor sentence, and it is anchored tightly enough
        # ("Загалом … N разів <verb>") that the global aggregate, which counts
        # "боєзіткнень" instead, can't satisfy it.
        hunt_section = count_section if opens_sentence else anchor_sentence

        # A figure in a front-wide sentence is the whole front's, however close
        # the anchor sits to it. msg 15068: "Від початку доби НА ФРОНТАХ
        # російсько-української війни відбулося 84 бойові зіткнення, із них
        # половина – на Курахівському та Покровському напрямках" — the anchor's
        # own sentence, and 84 is the front total that the two sectors split
        # half of. Only applies to a mid-sentence anchor: a direction paragraph
        # never opens with one of these markers.
        front_wide = bool(not opens_sentence and _FRONT_WIDE.search(anchor_sentence))

        # "No activity" sentinel. When the section opens with a phrase that
        # says nothing happened on this direction (e.g. "ознак формування
        # наступальних угруповань ворога не виявлено", "штурмових дій не
        # проводив"), counts must be None. Otherwise an unrelated cumulative
        # paragraph that follows (msg 37227: a ceasefire-regime aggregate
        # with "провів 119 штурмових дій") gets falsely attributed to this
        # direction and trips the global combat_engagements sanity check.
        # Runs on `section` (forward-only) so a leading-number pre-sentence
        # can't trip the sentinel.
        first_sentence = section.split(".", 1)[0]
        no_activity = re.search(
            r"ознак формування[^.]{0,80}не виявлено|"
            r"(?:активних|штурмових|бойових|наступальних)\s+дій\s+не\s+проводив",
            first_sentence,
            re.IGNORECASE | re.UNICODE,
        )

        # Try to extract attack / engagement count from section. Digits first;
        # if no digit, try Ukrainian word forms (e.g. "відбили п'ять
        # боєзіткнень", "вісім разів штурмував", "три атаки").
        # \w doesn't include the apostrophe variants Ukrainian uses inside
        # number words ("п'ять", "дев'ять"), so the word-capture group has to
        # include them explicitly or the regex stops at "п".
        # Compound Ukrainian numbers use two space-separated tokens
        # ("сорок чотири" = 44 for Pokrovsk-style "де захисники зупинили
        # сорок чотири атаки"), so NUMWORD allows an optional second token
        # and _ua_word_to_num sums them. The second token must NOT be the
        # adjective "ворож…" ("п'ять ворожих атак") — otherwise NUMWORD eats
        # it and _ua_word_to_num bails on the trailing non-number; the
        # optional `(?:ворож\w+\s+)?` in each noun anchor absorbs it instead.
        _NUMWORD = r"[\w'ʼ’]+(?:\s+(?!ворож)[\w'ʼ’]+)?"
        # "N разів" counts assaults only when no shelling verb follows it: a
        # direction paragraph can carry its shelling tally in the same form —
        # msg 43268: "агресор здійснив чотири атаки, … та 159 разів обстріляв
        # позиції наших військ" — and the position-free digit branch read the
        # 159 shellings as the attack count, ahead of the word-form "чотири".
        _RAZ = r"раз(?:ів|и)(?![\s,]+обстріл)"
        if no_activity:
            attacks = None
        else:
            attacks = _extract_count(
                hunt_section,
                # Digit: "N штурмов[ых|их дій]" / "N атак" / "N раз(ів|и)" / "N спроб"
                # / "N наступальних дій" / bare "N штурм[у|ів]" (accusative
                # singular, seen with "здійснили один штурм у напрямку").
                # "раз[ов]?[ив]" would over-match "разу"; `раз(?:ів|и)` catches
                # "разів" (gen. pl.) and "рази" (nom. pl., "24 рази атакували").
                # An optional "ворож…" adjective may sit between the number and
                # the noun ("12 ворожих атак", "34 ворожі штурми").
                r"(\d[\d\s]*\d|\d)\s*(?:ворож\w+\s+)?"
                r"(?:штурм|атак|бойов|боєзіткнен|наступальн|" + _RAZ + r"|спроб)",
                # Verb + NUMWORD + noun. Stems are chosen so `\w*` covers
                # every past-tense gender/number form:
                # - Past-tense root of "відбити" (repel) is "відбил-" for
                #   pl/f/n and "відбив" for m; also "відбито" (impersonal).
                # - `здійсн` covers здійснив / здійснила / здійснили /
                #   здійснене (the -в form isn't a prefix of the -л form,
                #   so `здійснив` alone missed the plural — the actual
                #   surface form used most in reports).
                # - `зупин` covers зупинив/зупинила/зупинили.
                # - `зафіксов` covers зафіксовано / зафіксували.
                # - `штурмува`, `атакува`, `наступа`, `намага`, `спробува`
                #   are the shared roots — again, the -в form of these is
                #   NOT a prefix of the -ла/-ли forms.
                # - `провів|провел` don't share a root prefix and are
                #   listed separately.
                # `штурм` (bare) matches singular "штурм" in addition to
                # "штурмових" — needed for "здійснили один штурм у бік Х".
                r"(?:відбил|відбито|відбив|відбул|здійсн|штурмува|атакува|"
                r"наступа|намага|спробува|зупин|зафіксов|провів|провел)\w*\s+"
                r"(" + _NUMWORD + r")\s+(?:ворож\w+\s+)?"
                r"(?:штурм|атак|бойов|боєзіткнен|наступальн|" + _RAZ + r"|спроб)",
            )
            if attacks is None:
                # Subject-first shape used by the channel when the verb
                # follows the count: "де окупанти шістнадцять разів
                # атакували" (Lyman 16) / "24 рази атакували" (Huliaipole) /
                # singular "21 раз атакували" / "один раз штурмували" /
                # "21 раз намагалися потіснити" (Pokrovsk 16:00). No leading
                # verb — anchor is `раз` + attack verb. The `(ів|и)` suffix is
                # optional to catch the nom./acc. singular "раз"; it can't
                # over-match "разу" (once, gen.) because a verb must follow
                # across a space and "разу" has no space after "раз".
                # Verb stems trimmed like above so plural/feminine past
                # forms are covered.
                attacks = _extract_count(
                    section if opens_sentence else anchor_sentence,
                    r"(\d[\d\s]*\d|\d)\s+раз(?:ів|и)?\s+"
                    r"(?:атакува|штурмува|намага|наступа|нападав)\w*",
                    r"(" + _NUMWORD + r")\s+раз(?:ів|и)?\s+"
                    r"(?:атакува|штурмува|намага|наступа|нападав)\w*",
                )
            if attacks is None:
                attacks = _extract_count(
                    count_section,
                    r"відби(?:то|ла|ли)\s*(\d[\d\s]*\d|\d)",
                    r"відби(?:то|ла|ли)\s+(" + _NUMWORD + r")",
                )
            if attacks is None:
                # Number-first, word-form, inverted register the channel adopted
                # ~Jul-2026 for hot sectors: the count LEADS the sentence and the
                # verb/subject follow — "Шістнадцять атак здійснив ворог на
                # Покровському напрямку" / "Сім атак окупантів зафіксовано на
                # Гуляйпільському напрямку" / "Дві спроби загарбників просунутися
                # відбивали на Лиманському напрямку" / "окупанти двічі атакували".
                # No verb precedes the number, so the verb-anchored branches
                # above miss it. The digit form of this shape is already caught
                # by the primary digit branch (position-free); this covers the
                # word form. Bare number+noun is permissive, so it runs LAST
                # (only when every anchored branch failed) and a negative
                # lookahead rejects the trailing ongoing clause ("Чотири
                # боєзіткнення досі тривають") so an ongoing-only paragraph
                # can't masquerade as an attack count.
                attacks = _extract_count(
                    anchor_sentence,
                    None,
                    r"(" + _NUMWORD + r")\s+(?:ворож\w+\s+)?"
                    r"(?:штурм|атак|бойов|боєзіткнен|наступальн|раз(?:ів|и)|спроб)\w*"
                    r"(?![\w\s]{0,30}трива)",
                )
            if attacks is None:
                # Adverbial word-number directly before an attempt/advance verb,
                # with no "раз" and no attack noun: "ворог двічі намагався
                # просунутися" / "тричі намагалися прорвати оборону". The verb
                # (намага/наступа) is the anchor; the count is the preceding
                # word-number. Last resort — only when nothing else matched.
                attacks = _extract_count(
                    anchor_sentence,
                    None,
                    r"(" + _NUMWORD + r")\s+(?:намага|наступа)\w*",
                )
            if attacks is None:
                # An adjective between the number and the noun: "здійснив одну
                # марну спробу", "дві марні спроби просунутися", "6 безуспішних
                # штурмових дій", "17 вороєих атак" (sic — the channel's typo
                # for "ворожих"). Every branch above needs number and noun
                # adjacent, except for a hardcoded "ворож…", which is why a
                # single mistyped letter was enough to drop the count.
                #
                # The slot is therefore ANY single word of 4+ characters rather
                # than a list of adjectives — a list only ever covers the
                # variants already seen, and this is a source that mistypes
                # them. The assault noun after it does the constraining: a
                # number, one word, then штурм/атак/спроб/наступальн is a shape
                # the reports don't produce by accident. Verified over the full
                # stored corpus.
                # `(?!ува)` keeps the noun slot from matching the VERB built on
                # the same root. Without it "Чотири невдалих спроби штурмувати"
                # lets the two-token _NUMWORD swallow "Чотири невдалих", fill
                # the adjective slot with the real noun "спроби", and land on
                # "штурмувати" — the regex matches, the number word doesn't
                # convert, and the count is lost. A verb can't be what's being
                # counted here, so excluding it costs nothing.
                _noun = r"(?:штурм(?!ува)|атак(?!ува)|спроб(?!ува)|наступальн)"
                attacks = _extract_count(
                    anchor_sentence,
                    r"(\d[\d\s]*\d|\d)\s+[\w'ʼ’]{4,}\s+" + _noun,
                    r"(" + _NUMWORD + r")\s+[\w'ʼ’]{4,}\s+" + _noun,
                    scan_all=True,
                )
            if attacks is None and _ATTACK_CONTEXT.search(anchor_sentence):
                # Position-free "N times", the counterpart of the position-free
                # noun branch at the top of this chain. The branches above are
                # anchored to a verb or a noun on one specific side of the
                # number, so counts the channel puts anywhere else fall through
                # all of them: "противник атакував двічі", "окупанти атакували
                # тричі", "ворог намагався покращити свої позиції один раз",
                # "один раз йшли в атаку", "двічі проводив штурмові дії",
                # "противник атакував 21 раз". Only two forms are safe to read
                # position-free: the adverbial numerals (двічі/тричі can only
                # mean "N times") and number + "раз". Scoped to the anchor's own
                # sentence and gated on _ATTACK_CONTEXT, so a number belonging
                # to a strike or shelling clause can't be read as an assault
                # count. "разу" (gen. sg., "жодного разу") can't match: the
                # suffix is optional but followed by \b, and "раз" + "у" has no
                # boundary between them.
                attacks = _extract_count(
                    anchor_sentence, None, r"\b(двічі|тричі)\b",
                )
                if attacks is None:
                    attacks = _extract_count(
                        anchor_sentence,
                        r"(\d[\d\s]*\d|\d)\s+раз(?:ів|и)?\b(?![\s,]+обстріл)",
                        r"(" + _NUMWORD + r")\s+раз(?:ів|и)?\b(?![\s,]+обстріл)",
                    )
            if attacks is None:
                # The 2024 running-total register: rather than "N assaults", the
                # report states how the COUNT moved — "кількість ворожих атак
                # зросла до 33", "кількість боєзіткнень складає 13", "агресор
                # наростив кількість штурмових дій до 11", "кількість спроб
                # росіян штурмувати наші позиції збільшилася до 3". The value
                # after the verb is the day's running total for the direction,
                # i.e. the same quantity every other branch extracts.
                #
                # Anchored on кількість/число + an assault noun so the global
                # daily aggregate, which uses the same wording at paragraph
                # start ("кількість бойових зіткнень становить N" — branch 4 of
                # _parse_combat_engagements), can't be read as a per-direction
                # value: this runs on the anchor's own sentence only.
                attacks = _extract_count(
                    anchor_sentence,
                    r"(?:кількіст|числ)\w*[^.;]{0,70}?"
                    r"(?:штурм|атак|боєзіткнен|спроб|наступальн)[^.;]{0,40}?"
                    r"(?:до|становить|складає|сягає|дорівнює)\s+(\d[\d\s]*\d|\d)",
                    r"(?:кількіст|числ)\w*[^.;]{0,70}?"
                    r"(?:штурм|атак|боєзіткнен|спроб|наступальн)[^.;]{0,40}?"
                    r"(?:до|становить|складає|сягає|дорівнює)\s+(" + _NUMWORD + r")",
                )
            if attacks is None and _SINGLE_ASSAULT.search(anchor_sentence):
                # Unnumbered singular assault → 1. Last resort: only when every
                # numbered branch failed. See _SINGLE_ASSAULT above.
                attacks = 1

            # Total-over-repelled override. The 2024–mid-2025 narrative style
            # states the same fighting twice: a TOTAL of enemy assaults ("агресор
            # сім разів штурмував…") plus the subset REPELLED ("зупинили шість
            # ворожих атак, ще одна триває" — 7 = 6 repelled + 1 ongoing). The
            # attack count is the total; the repelled-form branches above capture
            # only the subset, undercounting by the ongoing remainder. So if the
            # anchor's OWN sentence carries an explicit "N разів <verb>" total, it
            # wins. Bounded to anchor_sentence so a neighbour's "N разів … на X
            # напрямку" (a separate sentence / the next anchor) can't bleed in.
            if not no_activity:
                total = _extract_count(
                    anchor_sentence,
                    r"(\d[\d\s]*\d|\d)\s+раз(?:ів|и)?\s+"
                    r"(?:атакува|штурмува|намага|наступа|нападав)\w*",
                    r"(" + _NUMWORD + r")\s+раз(?:ів|и)?\s+"
                    r"(?:атакува|штурмува|намага|наступа|нападав)\w*",
                )
                if total is None:
                    # The total can also land a sentence AFTER the anchor when
                    # the report leads with the repelled subset and closes with
                    # an explicit summary (msg 25320: "…зупинили п'ять ворожих
                    # атак на Торецькому напрямку. Загалом ворог десять разів
                    # намагався…" — 10 is the total, 5 the repelled subset). The
                    # "Загалом" (in total) marker makes it same-direction, so it
                    # is safe to look past the anchor sentence into count_section
                    # for this form only. The global daily aggregate also opens
                    # with "Загалом" but counts "боєзіткнень", not "разів <verb>",
                    # so it isn't matched here.
                    total = _extract_count(
                        count_section,
                        r"Загалом[^.]{0,40}?(\d[\d\s]*\d|\d)\s+раз(?:ів|и)?\s+"
                        r"(?:атакува|штурмува|намага|наступа|нападав)\w*",
                        r"Загалом[^.]{0,40}?(" + _NUMWORD + r")\s+раз(?:ів|и)?\s+"
                        r"(?:атакува|штурмува|намага|наступа|нападав)\w*",
                    )
                if total is not None:
                    attacks = total

        # "N of M" first: one sentence carrying both figures, where the plain
        # ongoing patterns below would read whichever number comes first.
        #
        # Read FORWARD from the anchor rather than from `count_start`. The
        # backward extension exists to catch a leading count ("П'ять штурмових
        # дій … на Куп'янському напрямку"), but when upstream drops a period it
        # also swallows the tail of the previous direction's paragraph — msg
        # 41976 ends Lyman with "Одна з цих атак - триває" and no full stop,
        # which would hand Sloviansk that 1. These constructions always follow
        # the direction they belong to, so the forward window loses nothing.
        # …and stop at the last LINE break before the next anchor, not at the
        # anchor itself: the channel also inverts word order, putting the
        # figures BEFORE the direction they belong to ("10 з 25 боїв ще
        # тривають на Покровському напрямку"). Cut at the anchor and that
        # leading clause lands in the PREVIOUS direction's window, which is how
        # Kramatorsk came out with six attacks and ten of them ongoing.
        #
        # The line break is the right boundary rather than the last period,
        # because direction paragraphs are newline-delimited and an inverted
        # clause always shares its line with the anchor it belongs to. Cutting
        # at the last period instead drops a paragraph's own closing sentence
        # whenever upstream omits its full stop — "Чотири боєзіткнення досі
        # тривають" (msg 25063) and "ще одне боєзіткнення триває" (msg 32355)
        # both end their paragraph without one.
        forward_nl = text.rfind("\n", match.start(), end)
        forward_end = forward_nl if forward_nl != -1 else end
        forward_section = text[match.start():forward_end]
        of_total, of_ongoing = (
            (None, None) if no_activity else _of_construction(forward_section)
        )
        if of_total is not None and attacks is None:
            attacks = of_total

        if front_wide:
            attacks = None

        # Ongoing engagements: digit form or word form.
        if no_activity:
            ongoing = None
        elif of_ongoing is not None:
            ongoing = of_ongoing
        else:
            # Same forward cap as the "N of M" window above, for the same
            # reason: `count_section` runs to the next ANCHOR, so an inverted
            # neighbour ("10 з 25 боїв ще тривають на Покровському напрямку")
            # leaves its figures inside the PREVIOUS direction's window. The
            # backward reach is kept — the ongoing clause is sometimes what
            # opens the sentence ("Три боєзіткнення тривають на X напрямку").
            ongoing = _extract_count(
                text[count_start:forward_end],
                r"(\d[\d\s]*\d|\d)\s*(?:зіткнен|бо[ії]в|боєзіткнен|атак|спроб)"
                r"[\w\s]{0,30}трива",
                r"(" + _NUMWORD + r")\s+(?:зіткнен|бо[ії]в|боєзіткнен|атак|спроб)\w*"
                r"[\s\w]{0,30}\bтрива",
            )

        # Two-pass: first collect the direction names in THIS anchor that
        # survive stopword/dedupe filtering, so we know the effective group
        # size (paired anchors with one stopword — "На X, цих та Y" — count
        # as k=2, not k=3). Then emit each entry with the shared group_size
        # and, when k>1, a shared group_id (the match index, unique per post).
        anchor_names: list[str] = []
        for raw in (match.group(1), match.group(2), match.group(3)):
            if not raw:
                continue
            if raw.lower() in DIRECTION_STOP_WORDS:
                continue
            dir_name = _normalize_direction(raw)
            if (msg.id, dir_name) in seen:
                continue
            anchor_names.append(dir_name)
        # A narrative mention, not this direction's report: the anchor sits
        # inside prose and its sentence carries no count, no ongoing figure, no
        # "nothing happened" statement, and no number at all (or only a
        # front-wide one). Emit nothing — not even a NULL row — and leave the
        # direction unseen.
        #
        # The "no number" clause is what keeps this from swallowing a real
        # direction line the parser merely failed to read: "Сили оборони
        # зупинили одинадцять із тринадцяти ворожих атак на Костянтинівському
        # напрямку" is mid-sentence with an unparsed count, and must still emit
        # a NULL row so `unparsed_count` can flag it as a gap to fix.
        #
        # Skipping is what matters. The first anchor per direction wins (see
        # `seen` below), so a lead-paragraph mention doesn't merely add a bad
        # row, it CONSUMES the slot and locks the real paragraph out. msg 14661
        # opens with "ворог концентрував свої зусилля … на Краматорському та
        # Покровському напрямках" and states the actual figures further down —
        # "На Краматорському напрямку … відбили 12 атак", "На Покровському
        # напрямку … відбили 33 атаки". Both rows used to hold 145, the whole
        # front's total; stepping over the mention lets them hold 12 and 33.
        #
        # A no-activity mention is kept even when written this way ("Сьогодні
        # ворог не проявляв активності на Краматорському, Олександрівському та
        # Придніпровському напрямках") — that IS the direction's report, and
        # its NULL count is the correct answer rather than a missing one.
        if (
            not opens_sentence
            and not no_activity
            and attacks is None
            and ongoing is None
            and not _NO_ASSAULT.search(anchor_sentence)
            and (front_wide or not _HAS_NUMBER.search(anchor_sentence))
        ):
            continue

        # Suspected parser gap: no count came out, the paragraph isn't one of
        # the "nothing happened" forms, and it does talk about assaults. This is
        # the check that was missing for two years — every warning the pipeline
        # emitted was about a count that looked WRONG, none about one that was
        # never there, so quiet sectors could silently store NULL forever.
        # The sentence must also CONTAIN a number, otherwise there is nothing to
        # have missed: "нашими захисниками відбито атаки в районах …" reports
        # assaults without ever stating how many, and no parser change can fix
        # that. Requiring an unconsumed number is what separates "the channel
        # phrased a count in a way we don't read yet" — actionable — from "the
        # channel didn't give a count" — not.
        unparsed = bool(
            attacks is None
            and not no_activity
            and _ATTACK_CONTEXT.search(anchor_sentence)
            and not _NO_ASSAULT.search(anchor_sentence)
            and _HAS_NUMBER.search(anchor_sentence)
        )

        # "Respectively": one figure per direction rather than one shared
        # total. Gated on the marker AND on the count of numbers matching the
        # count of names, so it can't touch the ordinary paired anchor. The
        # slice starts after the anchor and stops at the marker, keeping the
        # sentence's other numbers out. See _respective_counts.
        per_direction = None
        if not no_activity and len(anchor_names) > 1:
            marker = re.search(r"відповідн\w*", anchor_sentence, re.IGNORECASE)
            if marker:
                per_direction = _respective_counts(
                    anchor_sentence[match.end() - count_start:marker.start()],
                    len(anchor_names),
                )

        # Each "respectively" figure is that direction's OWN total, so those
        # rows are group_size=1 — they must not be divided fair-share.
        group_size = 1 if per_direction else len(anchor_names)
        group_id = i if group_size > 1 else None
        for j, dir_name in enumerate(anchor_names):
            seen.add((msg.id, dir_name))
            entries.append(DirectionEntry(
                date=report_date,
                source=getattr(msg, "source", "telegram"),
                source_id=str(msg.id),
                direction=dir_name,
                attacks=per_direction[j] if per_direction else attacks,
                ongoing=ongoing,
                attacks_group_size=group_size,
                attacks_group_id=group_id,
                unparsed_count=unparsed and not per_direction,
                unparsed_text=anchor_sentence if unparsed and not per_direction else "",
            ))

    return entries


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

# Target DB shape lives in ./schema.sql alongside this file. Loaded at import
# time and applied via executescript() in open_db(). One-shot migrations
# stay in Python (see _migrate_to_source_keyed_schema below) — the .sql file
# only describes the *target* shape.
SCHEMA_PATH = Path(__file__).parent / "schema.sql"
SCHEMA = SCHEMA_PATH.read_text(encoding="utf-8")


def _migrate_to_source_keyed_schema(conn: sqlite3.Connection) -> None:
    """One-shot migration: legacy schema (single message_id INTEGER PK on posts)
    → (source, source_id) composite key. No-op when the source column already
    exists or when posts doesn't exist yet (fresh DB). Wraps every step in a
    single transaction so a crash mid-migration leaves the DB usable.
    """
    cols = {r[1] for r in conn.execute("PRAGMA table_info(posts)")}
    if "source" in cols or "message_id" not in cols:
        return  # already on the new schema, or no data yet

    log.info("Migrating posts/directions to (source, source_id) primary key…")
    with conn:
        # daily_combined references columns we're about to rename — drop first.
        conn.execute("DROP VIEW IF EXISTS daily_combined")

        conn.execute("""
            CREATE TABLE posts_new (
                source              TEXT    NOT NULL,
                source_id           TEXT    NOT NULL,
                date                TEXT    NOT NULL,
                message_date        TEXT    NOT NULL,
                snapshot_at         TEXT,
                text                TEXT    NOT NULL,
                url                 TEXT    NOT NULL,
                combat_engagements  INTEGER,
                missile_strikes     INTEGER,
                missiles_used       INTEGER,
                air_strikes         INTEGER,
                kabs_dropped        INTEGER,
                kamikaze_drones     INTEGER,
                shellings           INTEGER,
                mlrs_shellings      INTEGER,
                scraped_at          TEXT    NOT NULL,
                notes               TEXT,
                part                TEXT,
                PRIMARY KEY (source, source_id)
            )
        """)
        conn.execute("""
            INSERT INTO posts_new
            SELECT 'telegram', CAST(message_id AS TEXT),
                   date, message_date, snapshot_at, text, url,
                   combat_engagements, missile_strikes, missiles_used,
                   air_strikes, kabs_dropped, kamikaze_drones,
                   shellings, mlrs_shellings, scraped_at, notes, part
            FROM posts
        """)
        conn.execute("DROP TABLE posts")
        conn.execute("ALTER TABLE posts_new RENAME TO posts")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_posts_date ON posts(date)")

        conn.execute("""
            CREATE TABLE directions_new (
                source      TEXT    NOT NULL,
                source_id   TEXT    NOT NULL,
                direction   TEXT    NOT NULL,
                attacks     INTEGER,
                ongoing     INTEGER,
                PRIMARY KEY (source, source_id, direction),
                FOREIGN KEY (source, source_id)
                    REFERENCES posts(source, source_id) ON DELETE CASCADE
            )
        """)
        conn.execute("""
            INSERT INTO directions_new
            SELECT 'telegram', CAST(message_id AS TEXT),
                   direction, attacks, ongoing
            FROM directions
        """)
        conn.execute("DROP TABLE directions")
        conn.execute("ALTER TABLE directions_new RENAME TO directions")

        conn.execute("""
            CREATE VIEW daily_combined AS
            SELECT
                source,
                date,
                snapshot_at,
                MIN(message_date)              AS message_date,
                GROUP_CONCAT(source_id, ',')   AS source_ids,
                MAX(combat_engagements)        AS combat_engagements,
                MAX(missile_strikes)           AS missile_strikes,
                MAX(missiles_used)             AS missiles_used,
                MAX(air_strikes)               AS air_strikes,
                MAX(kabs_dropped)              AS kabs_dropped,
                MAX(kamikaze_drones)           AS kamikaze_drones,
                MAX(shellings)                 AS shellings,
                MAX(mlrs_shellings)            AS mlrs_shellings,
                GROUP_CONCAT(notes, ' | ')     AS notes
            FROM posts
            GROUP BY source, date, snapshot_at
        """)
    log.info("Migration complete.")


def _migrate_to_versioned_schema(conn: sqlite3.Connection) -> None:
    """One-shot migration: add `scraped_at` to the primary key so edits create a
    new version instead of overwriting. posts already HAS a populated scraped_at
    column, so we just promote it into the PK (no NULLs, no backfill); directions
    gains scraped_at copied from its parent post (one version each pre-migration).
    No-op on a fresh DB, the legacy message_id schema (handled earlier), or a DB
    already on the versioned schema.
    """
    info = list(conn.execute("PRAGMA table_info(posts)"))
    if not info:
        return  # fresh DB — executescript(SCHEMA) builds the versioned shape
    cols = {r[1] for r in info}
    pk_cols = {r[1] for r in info if r[5] > 0}  # r[5] = pk position (0 = not in PK)
    if "source" not in cols:
        return  # legacy message_id schema — the earlier migration runs first
    if "scraped_at" in pk_cols:
        return  # already versioned

    log.info("Migrating posts/directions to edit-versioned schema (scraped_at in PK)…")
    with conn:
        conn.execute("DROP VIEW IF EXISTS daily_combined")
        conn.execute("""
            CREATE TABLE posts_v (
                source TEXT NOT NULL, source_id TEXT NOT NULL, date TEXT NOT NULL,
                message_date TEXT NOT NULL, snapshot_at TEXT, text TEXT NOT NULL, url TEXT NOT NULL,
                combat_engagements INTEGER, missile_strikes INTEGER, missiles_used INTEGER,
                air_strikes INTEGER, kabs_dropped INTEGER, kamikaze_drones INTEGER,
                shellings INTEGER, mlrs_shellings INTEGER, scraped_at TEXT NOT NULL,
                notes TEXT, part TEXT,
                PRIMARY KEY (source, source_id, scraped_at)
            )
        """)
        conn.execute("""
            INSERT INTO posts_v SELECT
                source, source_id, date, message_date, snapshot_at, text, url,
                combat_engagements, missile_strikes, missiles_used, air_strikes,
                kabs_dropped, kamikaze_drones, shellings, mlrs_shellings,
                scraped_at, notes, part
            FROM posts
        """)
        conn.execute("""
            CREATE TABLE directions_v (
                source TEXT NOT NULL, source_id TEXT NOT NULL, scraped_at TEXT NOT NULL,
                direction TEXT NOT NULL, attacks INTEGER, ongoing INTEGER,
                PRIMARY KEY (source, source_id, scraped_at, direction),
                FOREIGN KEY (source, source_id, scraped_at)
                    REFERENCES posts(source, source_id, scraped_at) ON DELETE CASCADE
            )
        """)
        # Each (source, source_id) has exactly one version pre-migration, so the
        # join yields a single scraped_at per directions row.
        conn.execute("""
            INSERT INTO directions_v
            SELECT d.source, d.source_id, p.scraped_at, d.direction, d.attacks, d.ongoing
            FROM directions d
            JOIN posts p ON d.source = p.source AND d.source_id = p.source_id
        """)
        conn.execute("DROP TABLE directions")
        conn.execute("DROP TABLE posts")
        conn.execute("ALTER TABLE posts_v RENAME TO posts")
        conn.execute("ALTER TABLE directions_v RENAME TO directions")
    log.info("Edit-versioning migration complete.")


def open_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    # IMPORTANT: foreign_keys stays OFF during migration. If we DROP the old
    # posts table with FK enforcement active, the ON DELETE CASCADE on
    # directions wipes the directions table out from under us. Only turn
    # FK enforcement back on after both tables have been rebuilt.
    _migrate_to_source_keyed_schema(conn)
    _migrate_to_versioned_schema(conn)
    _migrate_add_direction_group_columns(conn)
    _migrate_add_targets_destroyed(conn)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def _migrate_add_direction_group_columns(conn: sqlite3.Connection) -> None:
    """Add `attacks_group_size` / `attacks_group_id` to `directions` on DBs
    that predate paired-anchor bookkeeping (2026-07). Additive: existing rows
    keep the safe default (`group_size=1`, `group_id=NULL`) until a
    `reparse.py --all` run repopulates them from parsed post text. No-op on
    fresh DBs (SCHEMA's CREATE TABLE already has the columns) and on any DB
    where the columns are already present."""
    info = list(conn.execute("PRAGMA table_info(directions)"))
    if not info:
        return  # directions doesn't exist yet — SCHEMA creates it with the columns
    cols = {r[1] for r in info}
    if "attacks_group_size" in cols:
        return  # already migrated
    log.info("Adding attacks_group_size / attacks_group_id to `directions`…")
    with conn:
        conn.execute(
            "ALTER TABLE directions ADD COLUMN "
            "attacks_group_size INTEGER NOT NULL DEFAULT 1"
        )
        conn.execute(
            "ALTER TABLE directions ADD COLUMN attacks_group_id INTEGER"
        )


def _migrate_add_targets_destroyed(conn: sqlite3.Connection) -> None:
    """Add `targets_destroyed` to `posts` on DBs that predate it (2026-08).
    Additive: existing rows stay NULL until a `reparse.py --all` repopulates
    them. Drops the covering index + daily_combined view so the executescript
    of SCHEMA that follows rebuilds both WITH the new column. No-op on a fresh
    DB (SCHEMA creates the column) or one already carrying it."""
    info = list(conn.execute("PRAGMA table_info(posts)"))
    if not info:
        return  # fresh DB — SCHEMA's CREATE TABLE already has the column
    if "targets_destroyed" in {r[1] for r in info}:
        return  # already migrated
    log.info("Adding targets_destroyed to `posts`…")
    with conn:
        conn.execute("ALTER TABLE posts ADD COLUMN targets_destroyed INTEGER")
        conn.execute("DROP INDEX IF EXISTS idx_posts_metrics")
        conn.execute("DROP VIEW IF EXISTS daily_combined")


# Aggregate metrics each report in the General Staff's daily cycle is expected
# to carry, keyed by the "станом на HH:MM" hour. Measured over every stored
# post from 2025-01-01 on (1 800 reports), as the share of reports of that hour
# where the parser found nothing:
#
#            kamikaze  shellings  KABs  air strikes  targets hit
#   08:00        1%       11%      1%       7%           4%
#   22:00        1%       12%      1%       3%          86%   ← no "уразили" line
#   16:00      100%       99%     55%      66%         100%   ← interim report
#
# So targets_destroyed is a morning-report metric, and the midday interim
# report (discontinued 2026-08-03, but still in the archive and still worth
# not warning about) carries only the engagement count. The remaining
# double-digit shellings share is parser debt this check is meant to surface,
# not an expectation that it stays that way.
#
# combat_engagements is deliberately absent: it has its own NULL warning above
# and would otherwise be reported twice.
_EXPECTED_METRICS = {
    "08:00": (
        "air_strikes", "kabs_dropped", "kamikaze_drones",
        "shellings", "targets_destroyed",
    ),
    "22:00": ("air_strikes", "kabs_dropped", "kamikaze_drones", "shellings"),
    "16:00": (),
}


def _sanity_check(
    summary: "DailySummary",
    directions: list["DirectionEntry"],
    text: str = "",
) -> None:
    """Emit WARN-level logs for parsed reports that look off.

    Cheap insurance against silent regressions when the channel changes wording:
    if any of these fire on a fresh scrape, the regexes probably need an update.
    """
    sid = summary.source_id
    src_tag = "" if summary.source == "telegram" else f"{summary.source}:"
    try:
        posted = (
            datetime.fromisoformat(summary.message_date)
            .astimezone(KYIV_TZ)
            .strftime("%Y-%m-%d %H:%M")
        )
        prefix = f"msg {src_tag}{sid} (posted {posted} Kyiv)"
    except ValueError:
        prefix = f"msg {src_tag}{sid}"

    # Late-2024 multi-part posts: part 2+ carries only direction breakdowns,
    # no aggregate. Skip the "missing combat" / unusual-direction warnings.
    is_multipart = summary.part is not None

    if summary.snapshot_at is None:
        log.warning(f"{prefix}: snapshot_at is NULL — header regex may have drifted")

    # Cross-check the global combat_engagements against per-direction
    # attacks and against a branch-4-only probe — two recovery layers:
    #
    # (a) branch-4 probe: when an earlier unanchored branch (1a or 3)
    #     grabbed a per-direction value, the global aggregate is often a
    #     clean kil_kist form ("кількість X зросла до N") that branch 4
    #     would catch in isolation. Compare its result against the
    #     current value and the max direction attacks. This catches the
    #     branch-3 case where combat ≥ max(directions) and the
    #     impossibility check below doesn't fire.
    #
    # (b) impossibility check: the global is the sum of all directions,
    #     so it must be ≥ the biggest individual direction. When it's
    #     not, branch 1a has almost certainly grabbed a per-direction "N
    #     бойових зіткнень" line. Retry the chain with branch 1a
    #     skipped; if a later branch returns a sane value, use it.
    #     Otherwise null the field.
    if summary.combat_engagements is not None and directions:
        max_attacks = max(
            (d.attacks for d in directions if d.attacks is not None),
            default=0,
        ) or 0
        stripped = _strip_markdown(text) if text else ""

        # (a) Branch-4 probe.
        if stripped:
            b4 = _parse_combat_engagements(stripped, only_branch_4=True)
            if (
                b4 is not None
                and b4 > summary.combat_engagements
                and b4 >= max_attacks
            ):
                bad_value = summary.combat_engagements
                log.warning(
                    f"{prefix}: combat_engagements ({bad_value}) looks "
                    f"like a per-direction value — branch 4 probe gives "
                    f"{b4} (>= max direction attacks {max_attacks}); "
                    f"preferring branch-4 value"
                )
                summary.combat_engagements = b4

        # (b) Impossibility recovery.
        if summary.combat_engagements < max_attacks:
            bad_value = summary.combat_engagements
            recovered = None
            if stripped:
                candidate = _parse_combat_engagements(stripped, skip_branch_1a=True)
                if candidate is not None and candidate >= max_attacks:
                    recovered = candidate
            if recovered is not None:
                log.warning(
                    f"{prefix}: combat_engagements ({bad_value}) "
                    f"< max direction attacks ({max_attacks}); "
                    f"recovered {recovered} by skipping branch 1a "
                    f"(misparsed per-direction value)"
                )
                summary.combat_engagements = recovered
            else:
                log.warning(
                    f"{prefix}: combat_engagements ({bad_value}) "
                    f"< max direction attacks ({max_attacks}) — impossible; "
                    f"clearing as likely per-direction value misparsed as global"
                )
                summary.combat_engagements = None

    if summary.combat_engagements is None and not is_multipart:
        log.warning(f"{prefix}: combat_engagements is NULL on an operational report")
    if not is_multipart:
        if not directions:
            log.warning(f"{prefix}: no directions parsed")
        elif not (5 <= len(directions) <= 20):
            log.warning(f"{prefix}: unusual direction count ({len(directions)})")
    if summary.combat_engagements is not None and not (0 <= summary.combat_engagements <= 500):
        log.warning(
            f"{prefix}: combat_engagements out of expected range "
            f"({summary.combat_engagements})"
        )
    corrections = [n for n in (summary.notes or "").split("; ") if n and n not in WORDING_NOTES]
    if corrections:
        log.warning(f"{prefix}: {'; '.join(corrections)}")
    # Surface direction labels that fell through _normalize_direction's
    # DIRECTION_NAMES lookup — those still contain Cyrillic and likely need
    # a new dict entry.
    for d in directions:
        if any("Ѐ" <= ch <= "ӿ" for ch in d.direction):
            log.warning(
                f"{prefix}: unmapped direction {d.direction!r} — "
                f"add a stem to DIRECTION_NAMES"
            )

    # Coverage, not correctness. Every other check here fires on a value that
    # looks WRONG; this one fires on a value that was never extracted, which is
    # how the per-direction word-form counts stayed broken from 2024 to 2026 —
    # a quiet sector storing NULL produced no signal anywhere in the pipeline.
    # `unparsed_count` is set by parse_directions, which has the anchor sentence
    # in hand; see the comment there for what qualifies.
    missed = [d.direction for d in directions if d.unparsed_count]
    if missed:
        # Quote the sentence. The whole point of this finding is that some
        # wording states a count no branch reads, and you cannot propose the
        # branch without seeing the wording.
        said = next((d.unparsed_text for d in directions if d.unparsed_count), "")
        log.warning(
            f"{prefix}: no attack count parsed for {', '.join(sorted(set(missed)))} — "
            f"the paragraph reports an assault and does contain a number, so this "
            f"is probably a wording no branch reads yet"
            + (f": {excerpt(said)}" if said else ""),
            extra=ann(title="gsua: possible direction-count gap"),
        )

    # Aggregate-metric coverage. Same reasoning as the direction check above,
    # for the top-level numbers: a metric the report states and the parser
    # doesn't read stores NULL, and NULL is indistinguishable from "the GS
    # didn't report it" once it's in the DB. So the expectation has to be
    # asserted here, where the report type is still known.
    #
    # It is asserted per report type rather than blanket-always, because the
    # three reports in the GS daily cycle carry different things and warning
    # on all of them for everything would fire on ~570 midday reports that are
    # correct — a panel nobody reads is the same as no panel. See
    # `_EXPECTED_METRICS` for the per-report lists and the numbers behind them.
    if not is_multipart:
        hour = (summary.snapshot_at or "")[11:16]
        expected = _EXPECTED_METRICS.get(hour)
        if expected is None:
            if summary.snapshot_at is not None:
                log.warning(
                    f"{prefix}: report at an unfamiliar snapshot hour {hour} — "
                    f"metric-coverage check skipped; if the channel has moved "
                    f"its schedule, add the hour to _EXPECTED_METRICS",
                    extra=ann(level="notice", title="gsua: unfamiliar report hour"),
                )
        else:
            missing = [f for f in expected if getattr(summary, f) is None]
            if missing:
                log.warning(
                    f"{prefix}: {hour} report is missing {', '.join(missing)} — "
                    f"this report normally carries "
                    f"{'them' if len(missing) > 1 else 'it'}, so either the "
                    f"wording changed or the GS omitted the line",
                    extra=ann(title="gsua: aggregate metric not parsed"),
                )


def upsert_report(
    conn: sqlite3.Connection,
    summary: "DailySummary",
    directions: list["DirectionEntry"],
    text: str,
    url: str,
) -> bool:
    """Store one operational report, edit-versioned.

    Append-only: if the post's latest stored version has identical `text`, this
    is a no-op (a re-scrape of an unchanged post). Otherwise — a new post or an
    edit — insert a NEW version (posts + directions tagged with a fresh
    `scraped_at`), never overwriting prior versions. Returns True if a version
    was written. Edits are detected by `text`; parser-only reprocessing is the
    job of reparse.py, not this path.
    """
    _sanity_check(summary, directions, text)

    prev = conn.execute(
        "SELECT text FROM posts WHERE source = ? AND source_id = ? "
        "ORDER BY scraped_at DESC LIMIT 1",
        (summary.source, summary.source_id),
    ).fetchone()
    if prev is not None and prev[0] == text:
        return False  # unchanged — no new version

    scraped_at = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO posts (
            source, source_id, date, message_date, snapshot_at, text, url,
            combat_engagements, missile_strikes, missiles_used, air_strikes,
            kabs_dropped, kamikaze_drones, shellings, mlrs_shellings,
            targets_destroyed, scraped_at, notes, part
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            summary.source, summary.source_id,
            summary.date, summary.message_date,
            summary.snapshot_at, text, url,
            summary.combat_engagements, summary.missile_strikes,
            summary.missiles_used, summary.air_strikes,
            summary.kabs_dropped, summary.kamikaze_drones,
            summary.shellings, summary.mlrs_shellings,
            summary.targets_destroyed,
            scraped_at,
            summary.notes,
            summary.part,
        ),
    )
    if directions:
        conn.executemany(
            """
            INSERT INTO directions (source, source_id, scraped_at, direction,
                attacks, ongoing, attacks_group_size, attacks_group_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (summary.source, summary.source_id, scraped_at, d.direction,
                 d.attacks, d.ongoing, d.attacks_group_size, d.attacks_group_id)
                for d in directions
            ],
        )
    return True


# ---------------------------------------------------------------------------
# Main scraping loop
# ---------------------------------------------------------------------------

def _gate_failure_reason(text: str) -> str:
    """For a text that failed is_operational_report, identify which clause
    failed. Used by --debug-rejected to make the rejection log useful.
    """
    stripped = _strip_markdown(text)
    if not re.search(OPERATIONAL_REPORT_PATTERNS[0], stripped):
        return "no 'Оперативна інформація' phrase"
    if not SNAPSHOT_RE.search(stripped):
        return "no 'станом на HH:MM DD.MM.YYYY' header"
    other_matches = sum(1 for p in OPERATIONAL_REPORT_PATTERNS[1:] if re.search(p, stripped))
    if other_matches < 1:
        return "no body markers (бойових зіткнень / (протягом) минулої доби / від початку доби)"
    return "(unknown — all gate checks passed?)"


def _process_message(conn: sqlite3.Connection, msg, debug_rejected: bool = False) -> bool:
    """Gate → parse → upsert one message. `msg` is anything with .id/.date/.text
    (a Telethon Message or a SimpleNamespace from the web path). Returns True if
    an operational report was upserted. Source defaults to 'telegram'."""
    text = msg.text
    if not is_operational_report(text):
        if debug_rejected:
            reason = _gate_failure_reason(text)
            preview = " ".join(text.split())[:200]
            log.info(f"REJECTED msg {msg.id} ({msg.date.date()}): {reason} | {preview!r}")
        return False
    summary = parse_summary(text, msg)
    if summary:
        dirs = parse_directions(text, msg, summary.date)
        url = f"https://t.me/{CHANNEL}/{msg.id}"
        return upsert_report(conn, summary, dirs, text, url)
    return False


# ---------------------------------------------------------------------------
# Web-preview source (public t.me/s/<channel> — no Telegram API account)
# ---------------------------------------------------------------------------
# A third fetch backend alongside telethon (and the separate Nitter/FB scripts).
# Parses the public channel preview as static HTML: clean, no credentials, no
# browser. Returns the SAME (id, date, text) the telethon path feeds to the
# shared parser. Full report text (incl. all directions) is present — verified
# against multi-KB GS reports. Best for the daily incremental CI pull; telethon
# remains the path for deep historical backfill.
_WEB_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"


class _TgPreviewParser(HTMLParser):
    """Extract (post id, ISO datetime, text) per message + the 'before' page id."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.posts: list[dict] = []
        self.cur: dict | None = None
        self._cap = 0
        self.next_before: str | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class", "")
        if tag == "div" and a.get("data-post") and "tgme_widget_message" in cls:
            self.cur = {"id": a["data-post"].split("/")[-1], "dt": None, "text": []}
            self.posts.append(self.cur)
        if tag == "div" and "tgme_widget_message_text" in cls:
            self._cap = 1
            return
        if self._cap:
            if tag == "div":
                self._cap += 1
            elif tag == "br" and self.cur:
                self.cur["text"].append("\n")
        if tag == "time" and self.cur and self.cur["dt"] is None and a.get("datetime"):
            self.cur["dt"] = a["datetime"]
        if tag == "a" and "tme_messages_more" in cls and a.get("data-before"):
            self.next_before = a["data-before"]

    def handle_endtag(self, tag):
        if self._cap and tag == "div":
            self._cap -= 1

    def handle_data(self, data):
        if self._cap and self.cur:
            self.cur["text"].append(data)


def _fetch_web(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _WEB_UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def iter_web_preview(channel: str, since_id: int, max_pages: int, sleep: float):
    """Yield (post_id:int, date:datetime UTC, text:str), newest first.

    Pages backwards via ?before=<id>. Stops once it reaches `since_id` (already
    stored) — pass since_id=0 to walk the full `max_pages` (date-windowed runs
    stop themselves by date in scrape_web)."""
    base = f"https://t.me/s/{channel}"
    before = None
    seen: set[int] = set()
    for _ in range(max_pages):
        url = base + (f"?before={before}" if before else "")
        p = _TgPreviewParser()
        p.feed(_fetch_web(url))
        page_ids: list[int] = []
        reached_known = False
        for post in p.posts:
            if not post["id"].isdigit():
                continue
            pid = int(post["id"])
            page_ids.append(pid)
            if pid in seen:
                continue
            seen.add(pid)
            if since_id and pid <= since_id:
                reached_known = True
                continue
            if not post["dt"]:
                continue
            dt = datetime.fromisoformat(post["dt"]).astimezone(timezone.utc)
            yield pid, dt, "".join(post["text"])
        if not page_ids or reached_known:
            break
        before = p.next_before or str(min(page_ids))
        time.sleep(sleep)


def _resume_min_id(conn: sqlite3.Connection) -> int:
    """Incremental resume point: checkpoint, else highest stored telegram id."""
    if CHECKPOINT_FILE.exists():
        try:
            return int(CHECKPOINT_FILE.read_text().strip())
        except ValueError:
            pass
    row = conn.execute(
        "SELECT MAX(CAST(source_id AS INTEGER)) FROM posts WHERE source = 'telegram'"
    ).fetchone()
    return int(row[0]) if row and row[0] else 0


def scrape_web(
    conn: sqlite3.Connection,
    since: datetime | None = None,
    until: datetime | None = None,
    debug_rejected: bool = False,
    max_pages: int = 80,
    sleep: float = 1.0,
):
    """Web-preview equivalent of scrape(): walk t.me/s/<channel> and upsert
    operational reports via the shared parser. No Telegram credentials."""
    explicit = since is not None or until is not None
    # Date-windowed runs scan from newest and stop by date; incremental runs stop
    # by id once they reach already-stored posts.
    since_id = 0 if explicit else _resume_min_id(conn)
    if since_id:
        log.info(f"[web] incremental: stopping at stored message_id ≤ {since_id}")
    log.info(
        f"[web] Fetching @{CHANNEL} preview "
        f"(since={since.date().isoformat() if since else 'auto'}, "
        f"until={until.date().isoformat() if until else 'now'})..."
    )

    count = found = 0
    last_id = since_id
    for pid, dt, text in iter_web_preview(CHANNEL, since_id, max_pages, sleep):
        if until is not None and dt > until:
            continue
        if since is not None and dt < since:
            break  # newest→oldest: everything below is older than the window
        count += 1
        last_id = max(last_id, pid)
        msg = SimpleNamespace(id=pid, date=dt, source="telegram", text=text)
        if _process_message(conn, msg, debug_rejected):
            found += 1
        if count % 200 == 0:
            conn.commit()
    conn.commit()
    log.info(f"[web] Done. Processed {count} messages, upserted {found} operational reports → {DB_PATH}")
    if not explicit and last_id > since_id:
        _save_checkpoint(last_id)


async def scrape(
    client: TelegramClient,
    conn: sqlite3.Connection,
    since: datetime | None = None,
    until: datetime | None = None,
    debug_rejected: bool = False,
):
    """Fetch messages from the GS channel, parse, and write to SQLite.

    Rate limiting strategy:
    - Telethon's iter_messages fetches in batches of 100 (one API call each).
    - We sleep BATCH_PAUSE seconds between batches to stay well under limits.
    - If Telegram sends a FloodWaitError anyway, we respect the wait time
      plus a small margin, then retry automatically.
    - A checkpoint file tracks the last processed message ID so you can
      resume if interrupted (Ctrl-C, network drop, etc.).
    - Each parsed report is upserted into the DB immediately, so even an
      interrupted run leaves a valid, queryable database.
    """
    # Telegram-only path — import telethon here so the Nitter→FB path can run
    # without telethon installed.
    from telethon.errors import FloodWaitError
    from telethon.tl.types import Message

    explicit_window = since is not None or until is not None
    offset_date = since if since is not None else SCRAPE_SINCE
    log.info(
        f"Fetching messages from @{CHANNEL} "
        f"(since={since.isoformat() if since else 'all'}, "
        f"until={until.isoformat() if until else 'now'})..."
    )

    # --- Resume from checkpoint if available, else from highest stored id ---
    # Skipped when the user asked for an explicit window: in that case we want
    # exactly that window, even if it overlaps already-stored posts (re-parse
    # via INSERT OR REPLACE).
    min_id = 0
    if not explicit_window:
        if CHECKPOINT_FILE.exists():
            try:
                min_id = int(CHECKPOINT_FILE.read_text().strip())
                log.info(f"Resuming from checkpoint: message_id > {min_id}")
            except ValueError:
                pass
        if min_id == 0:
            # source_id is TEXT now — only Telegram rows have integer-shaped ids,
            # so cast and filter explicitly.
            row = conn.execute(
                "SELECT MAX(CAST(source_id AS INTEGER)) FROM posts "
                "WHERE source = 'telegram'"
            ).fetchone()
            if row and row[0]:
                min_id = row[0]
                log.info(f"Resuming after highest stored message_id: {min_id}")

    count = 0
    batch_count = 0
    reports_found = 0
    last_msg_id = min_id

    try:
        async for msg in client.iter_messages(
            CHANNEL,
            reverse=True,
            offset_date=offset_date,
            min_id=min_id,
        ):
            if not isinstance(msg, Message) or not msg.text:
                continue

            if until is not None and msg.date > until:
                log.info(f"Reached --until ({until.isoformat()}); stopping.")
                break

            count += 1
            batch_count += 1
            last_msg_id = msg.id

            # --- Rate limiting: pause between batches ---
            if batch_count >= BATCH_SIZE:
                batch_count = 0
                log.debug(f"  Pausing {BATCH_PAUSE}s between batches...")
                await asyncio.sleep(BATCH_PAUSE)

            if count % 500 == 0:
                log.info(f"  ...processed {count} messages (at {msg.date.date()})")
                conn.commit()
                _save_checkpoint(msg.id)

            if _process_message(conn, msg, debug_rejected):
                reports_found += 1

    except FloodWaitError as e:
        wait = e.seconds + FLOOD_WAIT_MARGIN
        log.warning(
            f"FloodWaitError: Telegram says wait {e.seconds}s. "
            f"Sleeping {wait}s then resuming..."
        )
        conn.commit()
        _save_checkpoint(last_msg_id)
        await asyncio.sleep(wait)
        log.info("Retrying after flood wait. Re-run the script to continue.")

    except KeyboardInterrupt:
        log.info("Interrupted by user. Saving progress...")

    conn.commit()
    log.info(
        f"Done. Processed {count} messages total, "
        f"upserted {reports_found} operational reports → {DB_PATH}"
    )

    if last_msg_id > min_id:
        _save_checkpoint(last_msg_id)
        log.info("Checkpoint saved. Re-run to continue from where you left off.")
    else:
        if CHECKPOINT_FILE.exists():
            CHECKPOINT_FILE.unlink()
            log.info("Scrape complete. Checkpoint removed.")


def _save_checkpoint(msg_id: int):
    """Save the last processed message ID so we can resume later."""
    CHECKPOINT_FILE.parent.mkdir(parents=True, exist_ok=True)
    CHECKPOINT_FILE.write_text(str(msg_id))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _parse_date_arg(s: str, end_of_day: bool = False) -> datetime:
    try:
        d = datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {s!r}") from e
    if end_of_day:
        d = d.replace(hour=23, minute=59, second=59)
    return d


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Scrape @GeneralStaffZSU operational reports into SQLite.",
    )
    p.add_argument(
        "--since", type=lambda s: _parse_date_arg(s),
        help="Only fetch messages on or after this date (YYYY-MM-DD, UTC).",
    )
    p.add_argument(
        "--until", type=lambda s: _parse_date_arg(s, end_of_day=True),
        help="Only fetch messages on or before this date (YYYY-MM-DD, UTC, inclusive).",
    )
    p.add_argument(
        "--debug-rejected", action="store_true",
        help="Log each message that is_operational_report() rejects, with which "
             "gate component failed and a text preview. Use when scrolling a "
             "month and 'upserted 0' to figure out which gate clause changed.",
    )
    p.add_argument(
        "--source", choices=["telethon", "web"], default="telethon",
        help="Fetch backend: 'telethon' (Telegram API, needs TELEGRAM_API_* + a "
             "session; best for deep backfill) or 'web' (public t.me/s preview, "
             "no credentials; good for incremental/CI). Nitter/FB are separate "
             "scripts (scrape_twitter.py / scrape_facebook.py).",
    )
    p.add_argument("--max-pages", type=int, default=80, help="web: preview pages to walk (≈9–16 posts each)")
    p.add_argument("--sleep", type=float, default=1.0, help="web: delay between preview pages")
    return p.parse_args()


def report_changed(conn: sqlite3.Connection) -> bool:
    """Tell the workflow whether the full DB changed, so an unchanged one isn't
    re-uploaded: most runs land between GS reports and store nothing.

    `total_changes` is every row this connection inserted, updated or deleted —
    a new post, a new version of an edited one, and a migration in open_db
    that copies a table's rows — so it doesn't depend on each write path
    reporting for itself. (An ALTER that only adds a column changes no rows;
    that DB ships with the next real change.)"""
    changed = conn.total_changes > 0
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"changed={'true' if changed else 'false'}\n")
    log.info(f"[web] DB {'changed' if changed else 'unchanged'} ({conn.total_changes} row change(s))")
    return changed


async def main():
    args = parse_args()

    # Web-preview path: no Telegram credentials, no telethon — run synchronously.
    if args.source == "web":
        conn = open_db(DB_PATH)
        try:
            scrape_web(
                conn,
                since=args.since, until=args.until,
                debug_rejected=args.debug_rejected,
                max_pages=args.max_pages, sleep=args.sleep,
            )
            report_changed(conn)
        finally:
            conn.close()
        return

    if not API_ID or not API_HASH:
        print(
            "ERROR: Set TELEGRAM_API_ID and TELEGRAM_API_HASH (or use --source web).\n"
            "  1. Go to https://my.telegram.org → API development tools\n"
            "  2. Create an application to get your api_id and api_hash\n"
            "  3. Set them as environment variables or in a .env file:\n"
            "       TELEGRAM_API_ID=12345678\n"
            "       TELEGRAM_API_HASH=abcdef1234567890abcdef1234567890\n"
        )
        return

    from telethon import TelegramClient

    client = TelegramClient(SESSION_NAME, int(API_ID), API_HASH)

    # flood_sleep_threshold: if Telegram asks us to wait ≤ this many seconds,
    # Telethon will sleep automatically and retry. For longer waits, it raises
    # FloodWaitError so our code can save a checkpoint and exit gracefully.
    client.flood_sleep_threshold = 60  # auto-sleep for waits up to 60s

    conn = open_db(DB_PATH)
    try:
        async with client:
            await scrape(
                client, conn,
                since=args.since, until=args.until,
                debug_rejected=args.debug_rejected,
            )
    finally:
        conn.close()


if __name__ == "__main__":
    asyncio.run(main())
