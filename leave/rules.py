"""Leave rules that need no database.

Sources (see the report):
* Annual leave: at least 21 days a year, and at least 30 days once the
  employee has spent five consecutive years with the employer, taken in the
  year it is due (Saudi Labor Law, art. 109; HRSD, "Annual leave"). These
  are minimums: an organization may give more, never less.
* Leave days are working days: the Qiwa unified employment contract counts
  annual leave in working days, and MHRSD has interpreted it that way. The
  working week is the same as attendance (Sunday to Thursday).
"""

from datetime import date

from attendance.rules import working_days

ANNUAL_DAYS = 21
ANNUAL_DAYS_AFTER_FIVE_YEARS = 30
YEARS_FOR_LONGER_ANNUAL_LEAVE = 5
NOTE_MAX_LENGTH = 1000


def anniversary(hire_date, year):
    """The hire date in another year. Someone hired on 29 February has the
    anniversary on 28 February in years that are not leap years."""
    try:
        return hire_date.replace(year=year)
    except ValueError:
        return date(year, 2, 28)


def completed_years(hire_date, day):
    """Full years of service from hire_date up to day."""
    years = day.year - hire_date.year
    if day < anniversary(hire_date, day.year):
        years -= 1
    return max(years, 0)


def service_year(hire_date, day):
    """(first day, last day) of the service year that contains day. A service
    year starts on the hire date or one of its anniversaries."""
    years = completed_years(hire_date, day)
    start = anniversary(hire_date, hire_date.year + years)
    next_start = anniversary(hire_date, hire_date.year + years + 1)
    return start, date.fromordinal(next_start.toordinal() - 1)


def annual_entitlement(hire_date, day, days=ANNUAL_DAYS, days_after_five_years=ANNUAL_DAYS_AFTER_FIVE_YEARS):
    """Annual leave days for the service year that contains day. days and
    days_after_five_years are the organization's figures (never below the
    legal minimums of 21 and 30)."""
    if completed_years(hire_date, day) >= YEARS_FOR_LONGER_ANNUAL_LEAVE:
        return max(days_after_five_years or 0, ANNUAL_DAYS_AFTER_FIVE_YEARS)
    return max(days or 0, ANNUAL_DAYS)


def leave_working_days(start, end):
    """The working days (Sunday to Thursday) from start to end, both included."""
    return list(working_days(start, end))


def days_by_service_year(hire_date, days):
    """{service year start: [days]}: a request that crosses an anniversary is
    checked against the limit of each service year separately."""
    groups = {}
    for day in days:
        groups.setdefault(service_year(hire_date, day)[0], []).append(day)
    return groups


def overlaps(start, end, other_start, other_end):
    return start <= other_end and other_start <= end
