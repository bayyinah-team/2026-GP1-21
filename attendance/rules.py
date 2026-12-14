"""Attendance rules that need no database: working days, the late / early
flags and the displayed status of one day."""

from datetime import datetime, time, timedelta

# Python weekday(): Monday=0 ... Sunday=6. Friday and Saturday are the weekend.
WEEKEND = {4, 5}

ON_LEAVE = 'On leave'
ABSENT = 'Absent'
CHECKED_IN = 'Currently checked in'
MISSING_CHECK_OUT = 'Missing check-out'
NOT_CHECKED_IN = 'Not checked in yet'
LATE = 'Late'
EARLY_LEAVE = 'Early leave'
LATE_AND_EARLY = 'Late, Early leave'
ON_TIME = 'On time'

STATUSES = [ON_LEAVE, ABSENT, CHECKED_IN, MISSING_CHECK_OUT, NOT_CHECKED_IN,
            LATE, EARLY_LEAVE, LATE_AND_EARLY, ON_TIME]

# Check-in is allowed from this many hours before workday_start until workday_end.
CHECK_IN_OPENS_BEFORE_HOURS = 2

WEEKEND_MESSAGE = 'Attendance is only recorded on working days (Sunday to Thursday).'
LEAVE_MESSAGE = 'You are on approved leave today.'


def is_working_day(day):
    return day.weekday() not in WEEKEND


def working_days(start, end):
    """Every working day from start to end (both included)."""
    day = start
    while day <= end:
        if is_working_day(day):
            yield day
        day += timedelta(days=1)


def _shift(clock, minutes):
    # Times are compared on the same day, so add the minutes to a full datetime.
    return (datetime.combine(datetime.min, clock) + timedelta(minutes=minutes)).time()


def check_in_opens_at(workday_start):
    """Earliest check-in time: workday_start - 2 hours (not before midnight)."""
    minutes = workday_start.hour * 60 + workday_start.minute - CHECK_IN_OPENS_BEFORE_HOURS * 60
    return time(0, 0) if minutes <= 0 else time(minutes // 60, minutes % 60)


def check_in_window_error(check_in_time, workday_start, workday_end):
    """A message when check-in is not allowed at this time of day, else None."""
    opens = check_in_opens_at(workday_start)
    if check_in_time < opens:
        return f'Check-in opens at {opens:%H:%M}. You cannot check in this early.'
    if check_in_time >= workday_end:
        return f'Check-in is closed for today. The workday ended at {workday_end:%H:%M}.'
    return None


def is_late(check_in_time, workday_start, grace_minutes):
    """Late when the check-in is after workday_start + grace."""
    if check_in_time is None:
        return False
    return check_in_time > _shift(workday_start, grace_minutes)


def left_early(check_out_time, workday_end, grace_minutes):
    """Early leave when the check-out is before workday_end - grace."""
    if check_out_time is None:
        return False
    return check_out_time < _shift(workday_end, -grace_minutes)


def day_status(day, today, record=None, on_leave=False):
    """The status shown for one working day, in the order of the spec.

    record is the AttendanceRecord of that day (or None). Returns None for a
    future day, which is never shown."""
    if day > today:
        return None
    if on_leave:
        return ON_LEAVE
    checked_in = record is not None and record.check_in_time is not None
    if not checked_in:
        return ABSENT if day < today else NOT_CHECKED_IN
    if record.check_out_time is None:
        return CHECKED_IN if day == today else MISSING_CHECK_OUT
    if record.is_late and record.left_early:
        return LATE_AND_EARLY
    if record.is_late:
        return LATE
    if record.left_early:
        return EARLY_LEAVE
    return ON_TIME


def is_late_status(status):
    return status in (LATE, LATE_AND_EARLY)
