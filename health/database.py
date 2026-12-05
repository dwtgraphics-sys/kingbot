"""
database.py - SQLite storage for the CrownBot Account Health & Risk Mitigation System.

Implements section 1 of crownbot-account-health-design.md:
  task_run, task_minutes, conduct_reading, review_day, task_risk,
  char_state, state_log.

Only Python's standard library is used (sqlite3), so nothing has to be
installed on the Windows VPS. bot.py is the only writer.

All timestamps are stored as ISO 8601 UTC strings ("2026-12-05T06:55:00+00:00").
All day keys are UTC calendar days ("2026-12-05").
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterator, Optional

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

GLOBAL = "*"  # task_risk.char value for the global (all characters) row

STATE_FULL = "FULL_OPERATION"
STATE_SAFE = "SAFE_MODE"
STATE_HALTED = "HALTED"
STATES = (STATE_FULL, STATE_SAFE, STATE_HALTED)

RISK_HIGH = "HIGH"
RISK_UNKNOWN = "UNKNOWN"
RISK_OBSERVED_LOW = "OBSERVED_LOW"
RISKS = (RISK_HIGH, RISK_UNKNOWN, RISK_OBSERVED_LOW)

CAT_CITY = "city"
CAT_FIELD = "field"

# Seed for the risk matrix (design section 1, table).
DEFAULT_RISK_MATRIX = [
    # task,            category,  risk
    ("gather",         CAT_FIELD, RISK_HIGH),
    ("barbarians",     CAT_FIELD, RISK_HIGH),
    ("forts",          CAT_FIELD, RISK_HIGH),
    ("attack_baulur",  CAT_FIELD, RISK_HIGH),
    ("fill_pass",      CAT_FIELD, RISK_HIGH),
    ("train",          CAT_CITY,  RISK_UNKNOWN),
    ("research",       CAT_CITY,  RISK_UNKNOWN),
    ("build",          CAT_CITY,  RISK_UNKNOWN),
    ("claim_rewards",  CAT_CITY,  RISK_UNKNOWN),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_run (
  id        INTEGER PRIMARY KEY,
  char      TEXT NOT NULL,
  task      TEXT NOT NULL,
  start_utc TEXT NOT NULL,
  end_utc   TEXT NOT NULL,
  result    TEXT
);
CREATE INDEX IF NOT EXISTS ix_task_run_char ON task_run(char, start_utc);

CREATE TABLE IF NOT EXISTS task_minutes (
  char    TEXT NOT NULL,
  day_utc TEXT NOT NULL,
  task    TEXT NOT NULL,
  minutes REAL NOT NULL,
  PRIMARY KEY (char, day_utc, task)
);

CREATE TABLE IF NOT EXISTS conduct_reading (
  char   TEXT NOT NULL,
  ts_utc TEXT NOT NULL,
  score  INTEGER NOT NULL,
  PRIMARY KEY (char, ts_utc)
);

-- ambiguous = 1 when one reading gap spanned more than one 06:55 review,
-- so the delta cannot be split between days (design section 2).
CREATE TABLE IF NOT EXISTS review_day (
  char      TEXT NOT NULL,
  day_utc   TEXT NOT NULL,
  delta     INTEGER NOT NULL,
  penalised INTEGER NOT NULL,
  bot_on    INTEGER NOT NULL,
  ambiguous INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (char, day_utc)
);

CREATE TABLE IF NOT EXISTS task_risk (
  char        TEXT NOT NULL DEFAULT '*',
  task        TEXT NOT NULL,
  category    TEXT NOT NULL,
  risk        TEXT NOT NULL,
  blacklisted INTEGER NOT NULL DEFAULT 0,
  p_pen REAL, p_clean REAL, n_with INTEGER, n_without INTEGER,
  updated_utc TEXT,
  PRIMARY KEY (char, task)
);

CREATE TABLE IF NOT EXISTS char_state (
  char       TEXT PRIMARY KEY,
  state      TEXT NOT NULL,
  since_utc  TEXT NOT NULL,
  reason     TEXT,
  last_score INTEGER
);

CREATE TABLE IF NOT EXISTS state_log (
  id INTEGER PRIMARY KEY,
  char TEXT, ts_utc TEXT,
  from_state TEXT, to_state TEXT, reason TEXT, by TEXT
);
"""


# --------------------------------------------------------------------------- #
# Errors and time helpers
# --------------------------------------------------------------------------- #

class HealthDBError(Exception):
    """Raised when a database operation fails. Wraps sqlite3.Error with context."""


def utc_now() -> datetime:
    """Current time as an aware UTC datetime."""
    return datetime.now(timezone.utc)


def parse_ts(value) -> datetime:
    """
    Parse a timestamp into an aware UTC datetime.

    Accepts datetime objects (naive ones are taken as UTC) and ISO 8601
    strings, including a trailing 'Z'. Raises ValueError on bad input.
    """
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        s = value.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError as e:
            raise ValueError(f"bad timestamp {value!r}: {e}") from None
    else:
        raise ValueError(f"bad timestamp type {type(value).__name__}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_iso(dt: datetime) -> str:
    """Aware datetime -> ISO 8601 UTC string, second precision."""
    return parse_ts(dt).replace(microsecond=0).isoformat()


def day_key(dt: datetime) -> str:
    """UTC calendar day of a datetime, 'YYYY-MM-DD'."""
    return parse_ts(dt).date().isoformat()


# --------------------------------------------------------------------------- #
# Row types
# --------------------------------------------------------------------------- #

@dataclass
class Reading:
    char: str
    ts: datetime
    score: int


@dataclass
class ReviewDay:
    char: str
    day: str
    delta: int
    penalised: bool
    bot_on: bool
    ambiguous: bool


@dataclass
class CharState:
    char: str
    state: str
    since: datetime
    reason: Optional[str]
    last_score: Optional[int]


@dataclass
class RiskRow:
    char: str          # '*' or a character name (the row that was found)
    task: str
    category: str
    risk: str
    blacklisted: bool
    p_pen: Optional[float]
    p_clean: Optional[float]
    n_with: Optional[int]
    n_without: Optional[int]


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #

class HealthDB:
    """
    Thin data-access layer. Every public method either succeeds or raises
    HealthDBError (database problem) / ValueError (bad input).
    """

    def __init__(self, path: str = r"C:\RisBot\health.db"):
        self.path = path
        self._lock = threading.RLock()
        try:
            self._conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(SCHEMA)
            self._conn.commit()
        except sqlite3.Error as e:
            raise HealthDBError(f"cannot open health database {path!r}: {e}") from e
        self.seed_risk_matrix()

    # ---- plumbing --------------------------------------------------------- #

    @contextmanager
    def _tx(self, what: str) -> Iterator[sqlite3.Connection]:
        """One transaction; rolls back and raises HealthDBError on failure."""
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except sqlite3.Error as e:
                self._conn.rollback()
                raise HealthDBError(f"{what}: {e}") from e

    def _query(self, what: str, sql: str, args: tuple = ()) -> list:
        with self._lock:
            try:
                return self._conn.execute(sql, args).fetchall()
            except sqlite3.Error as e:
                raise HealthDBError(f"{what}: {e}") from e

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    # ---- task runs and minutes ------------------------------------------- #

    def add_task_run(self, char: str, task: str, start, end, result: str = "ok") -> None:
        """
        Store one finished task run and add its minutes to task_minutes.
        A run that crosses 00:00 UTC is split between the two days.
        """
        if not char or not task:
            raise ValueError("char and task are required")
        s, e = parse_ts(start), parse_ts(end)
        if e < s:
            raise ValueError(f"task run ends before it starts ({to_iso(s)} > {to_iso(e)})")
        with self._tx("add_task_run") as c:
            c.execute(
                "INSERT INTO task_run(char, task, start_utc, end_utc, result) VALUES (?,?,?,?,?)",
                (char, task, to_iso(s), to_iso(e), result),
            )
            for day, minutes in _split_by_utc_day(s, e):
                if minutes <= 0:
                    continue
                c.execute(
                    """INSERT INTO task_minutes(char, day_utc, task, minutes) VALUES (?,?,?,?)
                       ON CONFLICT(char, day_utc, task)
                       DO UPDATE SET minutes = minutes + excluded.minutes""",
                    (char, day, task, minutes),
                )

    def rebuild_task_minutes(self, char: Optional[str] = None) -> None:
        """Recompute task_minutes from task_run (task_run is the source of truth)."""
        where, args = ("WHERE char = ?", (char,)) if char else ("", ())
        rows = self._query("rebuild read", f"SELECT char, task, start_utc, end_utc FROM task_run {where}", args)
        with self._tx("rebuild_task_minutes") as c:
            c.execute(f"DELETE FROM task_minutes {where}", args)
            for r in rows:
                try:
                    s, e = parse_ts(r["start_utc"]), parse_ts(r["end_utc"])
                except ValueError:
                    continue  # skip a corrupt row instead of losing the whole rebuild
                for day, minutes in _split_by_utc_day(s, e):
                    if minutes > 0:
                        c.execute(
                            """INSERT INTO task_minutes(char, day_utc, task, minutes) VALUES (?,?,?,?)
                               ON CONFLICT(char, day_utc, task)
                               DO UPDATE SET minutes = minutes + excluded.minutes""",
                            (r["char"], day, r["task"], minutes),
                        )

    def minutes(self, char: str, day: str, task: str) -> float:
        rows = self._query("minutes",
                           "SELECT minutes FROM task_minutes WHERE char=? AND day_utc=? AND task=?",
                           (char, day, task))
        return float(rows[0]["minutes"]) if rows else 0.0

    def minutes_on_day(self, char: str, day: str) -> float:
        rows = self._query("minutes_on_day",
                           "SELECT COALESCE(SUM(minutes),0) AS m FROM task_minutes WHERE char=? AND day_utc=?",
                           (char, day))
        return float(rows[0]["m"])

    def minutes_by_task(self, char: str, day: str) -> list[tuple[str, float]]:
        """[(task, minutes)] for one character and UTC day, largest first."""
        rows = self._query("minutes_by_task",
                           "SELECT task, minutes FROM task_minutes WHERE char=? AND day_utc=? ORDER BY minutes DESC",
                           (char, day))
        return [(r["task"], float(r["minutes"])) for r in rows]

    def tasks_seen(self, char: str) -> list[str]:
        rows = self._query("tasks_seen", "SELECT DISTINCT task FROM task_minutes WHERE char=?", (char,))
        return [r["task"] for r in rows]

    # ---- conduct readings ------------------------------------------------- #

    def save_reading(self, char: str, ts, score: int) -> None:
        with self._tx("save_reading") as c:
            c.execute("INSERT OR REPLACE INTO conduct_reading(char, ts_utc, score) VALUES (?,?,?)",
                      (char, to_iso(ts), int(score)))

    def last_reading(self, char: str, before=None) -> Optional[Reading]:
        """Latest reading, optionally strictly before a time."""
        if before is None:
            rows = self._query("last_reading",
                               "SELECT ts_utc, score FROM conduct_reading WHERE char=? ORDER BY ts_utc DESC LIMIT 1",
                               (char,))
        else:
            rows = self._query("last_reading",
                               "SELECT ts_utc, score FROM conduct_reading WHERE char=? AND ts_utc < ? "
                               "ORDER BY ts_utc DESC LIMIT 1",
                               (char, to_iso(before)))
        if not rows:
            return None
        return Reading(char, parse_ts(rows[0]["ts_utc"]), int(rows[0]["score"]))

    def readings_since(self, char: str, since) -> list[Reading]:
        rows = self._query("readings_since",
                           "SELECT ts_utc, score FROM conduct_reading WHERE char=? AND ts_utc >= ? ORDER BY ts_utc",
                           (char, to_iso(since)))
        return [Reading(char, parse_ts(r["ts_utc"]), int(r["score"])) for r in rows]

    # ---- review days ------------------------------------------------------ #

    def upsert_review_day(self, char: str, day: str, delta: int, penalised: bool,
                          bot_on: bool, ambiguous: bool = False) -> None:
        with self._tx("upsert_review_day") as c:
            c.execute(
                """INSERT INTO review_day(char, day_utc, delta, penalised, bot_on, ambiguous)
                   VALUES (?,?,?,?,?,?)
                   ON CONFLICT(char, day_utc) DO UPDATE SET
                     delta=excluded.delta, penalised=excluded.penalised,
                     bot_on=excluded.bot_on, ambiguous=excluded.ambiguous""",
                (char, day, int(delta), int(bool(penalised)), int(bool(bot_on)), int(bool(ambiguous))),
            )

    def review_days(self, char: str, exclude_ambiguous: bool = True,
                    only_bot_on: bool = True) -> list[ReviewDay]:
        sql = "SELECT * FROM review_day WHERE char=?"
        if exclude_ambiguous:
            sql += " AND ambiguous=0"
        if only_bot_on:
            sql += " AND bot_on=1"
        sql += " ORDER BY day_utc"
        rows = self._query("review_days", sql, (char,))
        return [ReviewDay(char, r["day_utc"], int(r["delta"]), bool(r["penalised"]),
                          bool(r["bot_on"]), bool(r["ambiguous"])) for r in rows]

    # ---- risk matrix ------------------------------------------------------ #

    def seed_risk_matrix(self) -> None:
        """Insert the default global rows if missing (never overwrites)."""
        with self._tx("seed_risk_matrix") as c:
            for task, cat, risk in DEFAULT_RISK_MATRIX:
                c.execute(
                    "INSERT OR IGNORE INTO task_risk(char, task, category, risk, updated_utc) VALUES (?,?,?,?,?)",
                    (GLOBAL, task, cat, risk, to_iso(utc_now())),
                )

    def get_risk_row(self, char: str, task: str) -> Optional[RiskRow]:
        """The character's row if it exists, else the global row, else None."""
        rows = self._query(
            "get_risk_row",
            "SELECT * FROM task_risk WHERE task=? AND char IN (?, ?) "
            "ORDER BY CASE WHEN char=? THEN 0 ELSE 1 END LIMIT 1",
            (task, char, GLOBAL, char),
        )
        if not rows:
            return None
        r = rows[0]
        return RiskRow(r["char"], r["task"], r["category"], r["risk"], bool(r["blacklisted"]),
                       r["p_pen"], r["p_clean"], r["n_with"], r["n_without"])

    def global_tasks(self) -> list[str]:
        return [r["task"] for r in self._query("global_tasks", "SELECT task FROM task_risk WHERE char=?", (GLOBAL,))]

    def category(self, char: str, task: str) -> str:
        """Task category. Unknown tasks count as 'field' (the stricter group)."""
        row = self.get_risk_row(char, task)
        return row.category if row else CAT_FIELD

    def _ensure_char_row(self, c: sqlite3.Connection, char: str, task: str) -> None:
        """Copy the global row (or a default) into a per-character row before changing it."""
        g = self.get_risk_row(GLOBAL, task)
        c.execute(
            "INSERT OR IGNORE INTO task_risk(char, task, category, risk, updated_utc) VALUES (?,?,?,?,?)",
            (char, task, g.category if g else CAT_FIELD, g.risk if g else RISK_UNKNOWN, to_iso(utc_now())),
        )

    def set_risk(self, char: str, task: str, risk: str) -> None:
        if risk not in RISKS:
            raise ValueError(f"unknown risk {risk!r}")
        with self._tx("set_risk") as c:
            self._ensure_char_row(c, char, task)
            c.execute("UPDATE task_risk SET risk=?, updated_utc=? WHERE char=? AND task=?",
                      (risk, to_iso(utc_now()), char, task))

    def blacklist(self, char: str, task: str) -> None:
        """Blacklist a task for one character and raise its risk to HIGH."""
        with self._tx("blacklist") as c:
            self._ensure_char_row(c, char, task)
            c.execute("UPDATE task_risk SET blacklisted=1, risk=?, updated_utc=? WHERE char=? AND task=?",
                      (RISK_HIGH, to_iso(utc_now()), char, task))

    def clear_blacklist(self, char: str, task: str) -> bool:
        """Operator only. Returns True if a blacklist was cleared. Risk stays as it is."""
        with self._tx("clear_blacklist") as c:
            cur = c.execute("UPDATE task_risk SET blacklisted=0, updated_utc=? WHERE char=? AND task=? AND blacklisted=1",
                            (to_iso(utc_now()), char, task))
            return cur.rowcount > 0

    def is_blacklisted(self, char: str, task: str) -> bool:
        row = self.get_risk_row(char, task)
        return bool(row and row.blacklisted)

    def blacklisted_tasks(self, char: str) -> list[str]:
        rows = self._query("blacklisted_tasks",
                           "SELECT task FROM task_risk WHERE char=? AND blacklisted=1 ORDER BY task", (char,))
        return [r["task"] for r in rows]

    def update_stats(self, char: str, task: str, p_pen=None, p_clean=None,
                     n_with: Optional[int] = None, n_without: Optional[int] = None) -> None:
        with self._tx("update_stats") as c:
            self._ensure_char_row(c, char, task)
            c.execute(
                "UPDATE task_risk SET p_pen=?, p_clean=?, n_with=?, n_without=?, updated_utc=? WHERE char=? AND task=?",
                (p_pen, p_clean, n_with, n_without, to_iso(utc_now()), char, task),
            )

    # ---- character state -------------------------------------------------- #

    def get_state(self, char: str) -> Optional[CharState]:
        rows = self._query("get_state", "SELECT * FROM char_state WHERE char=?", (char,))
        if not rows:
            return None
        r = rows[0]
        return CharState(char, r["state"], parse_ts(r["since_utc"]), r["reason"], r["last_score"])

    def write_state(self, char: str, state: str, reason: str, ts=None) -> None:
        if state not in STATES:
            raise ValueError(f"unknown state {state!r}")
        with self._tx("write_state") as c:
            c.execute(
                """INSERT INTO char_state(char, state, since_utc, reason) VALUES (?,?,?,?)
                   ON CONFLICT(char) DO UPDATE SET state=excluded.state,
                     since_utc=excluded.since_utc, reason=excluded.reason""",
                (char, state, to_iso(ts or utc_now()), reason),
            )

    def set_last_score(self, char: str, score: int) -> None:
        with self._tx("set_last_score") as c:
            c.execute("UPDATE char_state SET last_score=? WHERE char=?", (int(score), char))

    def log_state(self, char: str, from_state: Optional[str], to_state: str,
                  reason: str, by: str, ts=None) -> None:
        with self._tx("log_state") as c:
            c.execute(
                "INSERT INTO state_log(char, ts_utc, from_state, to_state, reason, by) VALUES (?,?,?,?,?,?)",
                (char, to_iso(ts or utc_now()), from_state, to_state, reason, by),
            )

    def state_history(self, char: str, limit: int = 20) -> list[dict]:
        rows = self._query("state_history",
                           "SELECT * FROM state_log WHERE char=? ORDER BY id DESC LIMIT ?", (char, limit))
        return [dict(r) for r in rows]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _split_by_utc_day(start: datetime, end: datetime) -> list[tuple[str, float]]:
    """Split [start, end] into (UTC day, minutes) pieces at each 00:00 UTC."""
    out = []
    cur = start
    while cur < end:
        next_midnight = datetime(cur.year, cur.month, cur.day, tzinfo=timezone.utc) + timedelta(days=1)
        piece_end = min(end, next_midnight)
        out.append((cur.date().isoformat(), (piece_end - cur).total_seconds() / 60.0))
        cur = piece_end
    return out
