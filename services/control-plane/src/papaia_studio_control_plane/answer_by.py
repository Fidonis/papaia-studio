"""Until when a data subject request must be answered (GDPR Art. 12(3)).

One calendar month after it was received, for every kind and origin: the
person's own request and one a coordinator opened. A month without that day
ends on its last day (31 January, then 28 or 29 February).
"""

from __future__ import annotations

import calendar
from datetime import datetime

__all__ = ["answer_by"]

_MONTHS = 12


def answer_by(received: datetime) -> datetime:
    """The same time one calendar month later."""
    year, month = divmod(received.year * _MONTHS + received.month, _MONTHS)
    month += 1
    day = min(received.day, calendar.monthrange(year, month)[1])
    return received.replace(year=year, month=month, day=day)
