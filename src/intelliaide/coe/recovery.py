"""Temporal rule for "did this warning recover?", shared across steps.

Step 7 decides whether a chain step clears a warning; step 8 decides the
same thing for a node episode. Both load the same reason vocabulary
(``condition_recovery_reasons`` / ``happy_ending_positive_reasons``),
but each used to implement the comparison itself -- step 8 with a plain
set intersection that ignored time. A recovery that lands *inside* an
aggregated failure interval (warning 09:00-11:00, recovery at 10:00)
then looked like a resolution in one step and an open failure in the
other, and the step-8 view hid the warning entirely.

The predicate lives here so the two steps cannot drift again. Only the
comparison is shared: each step keeps its own rule loading, because
step 7 reads the rules from config while step 8 reads them back out of
the written document.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional


def parse_step_timestamp(value: str) -> Optional[datetime]:
    """Parse a chain-step timestamp, or None when it is unusable."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def step_datetime(step: dict, prefer_last: bool = True) -> Optional[datetime]:
    """Parse a chain step's timestamp (last_seen preferred by default)."""
    if prefer_last:
        value = step.get("last_seen") or step.get("first_seen") or ""
    else:
        value = step.get("first_seen") or step.get("last_seen") or ""
    return parse_step_timestamp(value)


def recovery_follows_failure(warn_step: dict, recovery_step: dict) -> bool:
    """True when the recovery demonstrably post-dates the last failure seen.

    Compares the recovery's *first* observation against the warning's
    *last* occurrence, strictly later: a recovery landing inside an
    aggregated failure interval (warning 09:00-11:00, recovery 10:00)
    does not clear it, and a recovery at exactly 11:00 is not "after"
    the failure either.

    When either side lacks a parsable timestamp there is nothing to
    compare, so chain position is the only evidence and the positional
    verdict stands (True). Callers that have no ordering of their own
    must not rely on that fallback.
    """
    warn_ts = step_datetime(warn_step)
    recovery_ts = step_datetime(recovery_step, prefer_last=False)
    if warn_ts is None or recovery_ts is None:
        return True
    return recovery_ts > warn_ts
