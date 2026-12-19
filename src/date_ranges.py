from datetime import datetime


def _apply_timezone(value: datetime, reference: datetime) -> datetime:
    if reference.tzinfo is None:
        return value

    localize = getattr(reference.tzinfo, "localize", None)
    if localize:
        return localize(value)
    return value.replace(tzinfo=reference.tzinfo)


def month_bounds(date: datetime) -> tuple[datetime, datetime]:
    """Return the start of this month and the start of the next month."""
    month_start = datetime(date.year, date.month, 1)
    if date.month == 12:
        next_month_start = datetime(date.year + 1, 1, 1)
    else:
        next_month_start = datetime(date.year, date.month + 1, 1)

    return (
        _apply_timezone(month_start, date),
        _apply_timezone(next_month_start, date),
    )