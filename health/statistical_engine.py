"""
statistical_engine.py - daily task-vs-penalty correlation (design section 2).

For each character and task, compare penalty rates on UTC days the task ran
against days it did not:

    p_pen   = penalty_days_with(task)    / days_with(task)
    p_clean = penalty_days_without(task) / days_without(task)
    if days_with >= 5 and days_without >= 3 and p_pen > p_clean + 0.30:
        blacklist(char, task)

Rules (from the design):
  * Only non-ambiguous days on which the bot ran (bot_on = 1) are used.
  * A task with no "without" days, or whose day set is identical to another
    task's, is reported as NOT SEPARABLE instead of getting a verdict.
  * The engine never un-blacklists. Only the operator clears a blacklist.
  * The engine never lowers a HIGH task. OBSERVED_LOW is only a label for
    UNKNOWN tasks after >= 14 days with no excess penalty; it grants nothing.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Optional

from .database import (HealthDB, HealthDBError, RISK_HIGH, RISK_OBSERVED_LOW,
                      RISK_UNKNOWN)

log = logging.getLogger("health.engine")

# Verdicts
V_INSUFFICIENT = "insufficient_data"
V_NOT_SEPARABLE = "not_separable"
V_BLACKLISTED = "blacklisted"                  # blacklisted by this run
V_ALREADY_BLACKLISTED = "already_blacklisted"  # stats updated, blacklist kept
V_OBSERVED_LOW = "observed_low"
V_NO_SIGNAL = "no_signal"
V_ERROR = "error"


@dataclass
class TaskVerdict:
    task: str
    verdict: str
    n_with: int = 0
    n_without: int = 0
    p_pen: Optional[float] = None
    p_clean: Optional[float] = None
    partners: list[str] = field(default_factory=list)  # tasks it can't be separated from
    note: str = ""


class CorrelationEngine:
    """Runs the correlation test. Call run(char) once a day after the review is recorded."""

    def __init__(self, db: HealthDB,
                 alert: Optional[Callable[[str], None]] = None,
                 min_with: int = 5,
                 min_without: int = 3,
                 margin: float = 0.30,
                 observed_low_days: int = 14):
        self.db = db
        self.alert = alert or (lambda msg: log.warning(msg))
        self.min_with = min_with
        self.min_without = min_without
        self.margin = margin
        self.observed_low_days = observed_low_days

    # ------------------------------------------------------------------ #

    def all_tasks(self, char: str) -> list[str]:
        """Tasks in the global risk matrix plus any task this character has run."""
        return sorted(set(self.db.global_tasks()) | set(self.db.tasks_seen(char)))

    def run(self, char: str) -> list[TaskVerdict]:
        """Evaluate every task for one character. Never raises on a single task's failure."""
        try:
            days = self.db.review_days(char, exclude_ambiguous=True, only_bot_on=True)
            tasks = self.all_tasks(char)
            # day sets per task: {task: frozenset(days where minutes > 0)}
            day_sets = {t: frozenset(d.day for d in days if self.db.minutes(char, d.day, t) > 0)
                        for t in tasks}
        except HealthDBError as e:
            log.error("engine: cannot read data for %s: %s", char, e)
            return [TaskVerdict(task="*", verdict=V_ERROR, note=str(e))]

        results = []
        for task in tasks:
            try:
                results.append(self._evaluate(char, task, days, day_sets))
            except (HealthDBError, ValueError, ZeroDivisionError) as e:
                log.error("engine: %s/%s failed: %s", char, task, e)
                results.append(TaskVerdict(task=task, verdict=V_ERROR, note=str(e)))
        return results

    # ------------------------------------------------------------------ #

    def _evaluate(self, char, task, days, day_sets) -> TaskVerdict:
        with_set = day_sets[task]
        with_t = [d for d in days if d.day in with_set]
        without_t = [d for d in days if d.day not in with_set]
        n_w, n_wo = len(with_t), len(without_t)
        row = self.db.get_risk_row(char, task)
        already = bool(row and row.blacklisted)

        # 1) Never ran without it -> cannot be compared at all.
        if n_w > 0 and n_wo == 0:
            self.db.update_stats(char, task, n_with=n_w, n_without=0)
            return TaskVerdict(task, V_NOT_SEPARABLE, n_w, 0,
                               note="task ran on every reviewed day; switch it off for a week by schedule to test it")

        # 2) Not enough days on either side.
        if n_w < self.min_with or n_wo < self.min_without:
            self.db.update_stats(char, task, n_with=n_w, n_without=n_wo)
            return TaskVerdict(task, V_ALREADY_BLACKLISTED if already else V_INSUFFICIENT, n_w, n_wo)

        # 3) Ran on exactly the same days as another task -> confounded.
        partners = sorted(t for t, s in day_sets.items() if t != task and s == with_set)
        if partners:
            self.db.update_stats(char, task, n_with=n_w, n_without=n_wo)
            return TaskVerdict(task, V_NOT_SEPARABLE, n_w, n_wo, partners=partners,
                               note="always ran together with " + ", ".join(partners))

        # 4) The test.
        p_pen = sum(d.penalised for d in with_t) / n_w
        p_clean = sum(d.penalised for d in without_t) / n_wo
        self.db.update_stats(char, task, p_pen, p_clean, n_w, n_wo)

        if already:
            # Stats refreshed; blacklist is never removed automatically.
            return TaskVerdict(task, V_ALREADY_BLACKLISTED, n_w, n_wo, p_pen, p_clean)

        if p_pen > p_clean + self.margin:
            self.db.blacklist(char, task)  # also sets risk HIGH
            self.alert(f"{char}: {task} blacklisted "
                       f"(penalty {p_pen:.0%} with vs {p_clean:.0%} without, {n_w}/{n_wo} days)")
            return TaskVerdict(task, V_BLACKLISTED, n_w, n_wo, p_pen, p_clean)

        current = row.risk if row else RISK_UNKNOWN
        if current == RISK_UNKNOWN and n_w >= self.observed_low_days and p_pen <= p_clean:
            self.db.set_risk(char, task, RISK_OBSERVED_LOW)  # informational only
            return TaskVerdict(task, V_OBSERVED_LOW, n_w, n_wo, p_pen, p_clean)

        # HIGH tasks are never promoted; everything else: no verdict.
        return TaskVerdict(task, V_NO_SIGNAL, n_w, n_wo, p_pen, p_clean,
                           note="HIGH risk is never lowered" if current == RISK_HIGH else "")


def format_report(char: str, results: list[TaskVerdict]) -> str:
    """Plain-text summary for Telegram or the log."""
    lines = [f"Engine report - {char}"]
    for r in results:
        stats = ""
        if r.p_pen is not None:
            stats = f" pen {r.p_pen:.0%} vs clean {r.p_clean:.0%}"
        extra = f" ({r.note})" if r.note else ""
        lines.append(f"- {r.task}: {r.verdict} [{r.n_with}/{r.n_without} days]{stats}{extra}")
    return "\n".join(lines)
