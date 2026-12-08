"""A daily ceiling on language-model calls, so cost and abuse are bounded.

Every call that leaves for a model (Claude, Nugen) asks `acquire()` first. When the
day's budget is spent, it says no and the caller uses the built-in deterministic
reasoning instead, which is always available: the product keeps working, the bill
stops growing, and the UI says so rather than going quiet.

Two limits, both per UTC day:
* a global ceiling (`AI_DAILY_CALL_LIMIT`) protecting the account;
* a per-traveler ceiling (`AI_DAILY_CALLS_PER_TRAVELER`) so one user cannot spend
  everyone's share. Calls with no traveler (extraction, narratives) count only
  against the global one.
A limit of 0 means unlimited.

State is in memory, per process. That is right for the single web instance this
project deploys to; with several workers each has its own counters, so the real
ceiling is `limit x workers`. Move the counters to Redis or the database if that
matters.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from datetime import datetime

from app.config import get_settings
from app.core.datetime_utils import utcnow_naive


class LlmBudget:
    def __init__(self, clock=utcnow_naive):
        self._clock = clock
        self._lock = threading.Lock()
        self._day: str = ""
        self._used = 0
        self._blocked = 0
        self._by_traveler: dict[str, int] = defaultdict(int)

    def _roll(self, now: datetime) -> None:
        today = now.date().isoformat()
        if today != self._day:
            self._day, self._used, self._blocked = today, 0, 0
            self._by_traveler = defaultdict(int)

    @staticmethod
    def _limits() -> tuple[int, int]:
        s = get_settings()
        return max(0, s.ai_daily_call_limit), max(0, s.ai_daily_calls_per_traveler)

    def _denied(self, traveler_id: str | None) -> str | None:
        daily, per_traveler = self._limits()
        if daily and self._used >= daily:
            return "daily"
        if traveler_id and per_traveler and self._by_traveler[traveler_id] >= per_traveler:
            return "traveler"
        return None

    def check(self, traveler_id: str | None = None) -> str | None:
        """Why a call would be refused right now ('daily' / 'traveler'), without
        spending anything. None means it would be allowed."""
        with self._lock:
            self._roll(self._clock())
            return self._denied(traveler_id)

    def acquire(self, traveler_id: str | None = None) -> bool:
        """Spend one call. False means the budget is spent: do not call the model."""
        with self._lock:
            self._roll(self._clock())
            if self._denied(traveler_id):
                self._blocked += 1
                return False
            self._used += 1
            if traveler_id:
                self._by_traveler[traveler_id] += 1
            return True

    def snapshot(self, traveler_id: str | None = None) -> dict:
        with self._lock:
            self._roll(self._clock())
            daily, per_traveler = self._limits()
            return {
                "day": self._day,
                "usedToday": self._used,
                "dailyLimit": daily or None,
                "remainingToday": None if not daily else max(0, daily - self._used),
                "blockedToday": self._blocked,
                "perTravelerLimit": per_traveler or None,
                "yourUsedToday": self._by_traveler[traveler_id] if traveler_id else None,
            }

    def reset(self) -> None:
        with self._lock:
            self._day, self._used, self._blocked = "", 0, 0
            self._by_traveler = defaultdict(int)


_budget = LlmBudget()


def budget() -> LlmBudget:
    return _budget
