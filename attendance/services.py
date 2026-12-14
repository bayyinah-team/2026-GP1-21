"""Shared attendance logic. Every endpoint (and any later feature) gets the
displayed status from here, so it is calculated the same way everywhere."""

import calendar
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import AttendanceRecord, Employee, LeaveRequest

from . import rules

# All attendance dates and times are Saudi Arabia time, taken from the server.
RIYADH = ZoneInfo('Asia/Riyadh')
APPROVED_LEAVE = 'approved'
LATE_WARNING_AT = 3


class AttendanceError(Exception):
    """A rule was broken; the message is shown to the user (HTTP 400)."""


def now():
    """The current Saudi Arabia date and time (tests patch this)."""
    return timezone.now().astimezone(RIYADH)


def today():
    return now().date()


def clock(moment):
    """Time of day kept to the second."""
    return moment.time().replace(microsecond=0)


def format_time(value):
    return value.strftime('%H:%M') if value else None


# ---------- Leave (read from LeaveRequest, never stored in AttendanceRecord) ----------

def leave_days(employee_ids, start, end):
    """{employee_id: {dates}} of approved leave between start and end."""
    days = {}
    leaves = LeaveRequest.objects.filter(
        employee_id__in=list(employee_ids),
        status__iexact=APPROVED_LEAVE,
        start_date__isnull=False,
        start_date__lte=end,
    ).values('employee_id', 'start_date', 'end_date')
    for leave in leaves:
        last = leave['end_date'] or leave['start_date']
        day = max(leave['start_date'], start)
        while day <= min(last, end):
            days.setdefault(leave['employee_id'], set()).add(day)
            day += timedelta(days=1)
    return days


def is_on_leave(employee, day):
    return day in leave_days([employee.pk], day, day).get(employee.pk, set())


# ---------- Months and rows ----------

def parse_month(raw):
    """'YYYY-MM' -> (first day, last day). Defaults to the current month.
    Raises AttendanceError when the value is not a valid month."""
    if not raw:
        current = today()
        year, month = current.year, current.month
    else:
        try:
            year_text, month_text = raw.split('-')
            year, month = int(year_text), int(month_text)
            date(year, month, 1)
        except (ValueError, TypeError):
            raise AttendanceError('Enter the month as YYYY-MM.') from None
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def row(day, status, record):
    return {
        'date': day.isoformat(),
        'day': day.strftime('%A'),
        'check_in_time': format_time(record.check_in_time) if record else None,
        'check_out_time': format_time(record.check_out_time) if record else None,
        'is_late': bool(record and record.is_late),
        'left_early': bool(record and record.left_early),
        'status': status,
    }


def employee_rows(employees, start, end):
    """{employee_id: [row, ...]} for every working day from start to end,
    without future days and without days before the employee's hire date."""
    current = today()
    end = min(end, current)
    employees = list(employees)
    ids = [employee.pk for employee in employees]
    records = {
        (record.employee_id, record.attendance_date): record
        for record in AttendanceRecord.objects.filter(
            employee_id__in=ids, attendance_date__range=(start, end),
        )
    } if start <= end else {}
    leaves = leave_days(ids, start, end) if start <= end else {}
    rows = {}
    for employee in employees:
        first = max(start, employee.hire_date) if employee.hire_date else start
        result = []
        for day in rules.working_days(first, end):
            record = records.get((employee.pk, day))
            on_leave = day in leaves.get(employee.pk, set())
            result.append(row(day, rules.day_status(day, current, record, on_leave), record))
        rows[employee.pk] = result
    return rows


def summary(rows):
    """Counts shown above the monthly table. Late counts every late check-in
    (also on a day with a missing check-out); leave days are not counted."""
    return {
        'late': sum(1 for row in rows if row['is_late'] and row['status'] != rules.ON_LEAVE),
        'missing_check_out': sum(1 for row in rows if row['status'] == rules.MISSING_CHECK_OUT),
        'absent': sum(1 for row in rows if row['status'] == rules.ABSENT),
    }


def late_counts_this_month(employees):
    """{employee_id: number of late days in the current month}."""
    start, end = parse_month(None)
    return {
        employee_id: summary(rows)['late']
        for employee_id, rows in employee_rows(employees, start, end).items()
    }


# ---------- Today ----------

def today_state(employee):
    """What the home card and the navigation button show."""
    moment = now()
    day = moment.date()
    org = employee.user.org
    record = AttendanceRecord.objects.filter(employee=employee, attendance_date=day).first()
    weekend = not rules.is_working_day(day)
    on_leave = is_on_leave(employee, day)
    if weekend:
        state = 'weekend'
    elif on_leave:
        state = 'on_leave'
    elif record is None or record.check_in_time is None:
        state = 'not_checked_in'
    elif record.check_out_time is None:
        state = 'checked_in'
    else:
        state = 'checked_out'
    window = None
    if state == 'not_checked_in':
        time_now = clock(moment)
        if time_now < rules.check_in_opens_at(org.workday_start):
            state, window = 'too_early', rules.check_in_window_error(time_now, org.workday_start, org.workday_end)
        elif time_now >= org.workday_end:
            state, window = 'check_in_closed', rules.check_in_window_error(time_now, org.workday_start, org.workday_end)
    return {
        'date': day.isoformat(),
        'day': day.strftime('%A'),
        'state': state,
        'is_weekend': weekend,
        'on_leave': on_leave,
        'can_check_in': state == 'not_checked_in',
        'can_check_out': state == 'checked_in',
        'check_in_time': format_time(record.check_in_time) if record else None,
        'check_out_time': format_time(record.check_out_time) if record else None,
        'is_late': bool(record and record.is_late),
        'left_early': bool(record and record.left_early),
        'status': None if weekend else rules.day_status(day, day, record, on_leave),
        'workday_start': format_time(org.workday_start),
        'workday_end': format_time(org.workday_end),
        'grace_minutes': org.grace_minutes,
        'check_in_opens_at': format_time(rules.check_in_opens_at(org.workday_start)),
        'message': window,
    }


# ---------- Check in / out ----------

def check_in(employee):
    moment = now()
    day, time_now = moment.date(), clock(moment)
    if not rules.is_working_day(day):
        raise AttendanceError(rules.WEEKEND_MESSAGE)
    if is_on_leave(employee, day):
        raise AttendanceError(rules.LEAVE_MESSAGE)
    org = employee.user.org
    window_error = rules.check_in_window_error(time_now, org.workday_start, org.workday_end)
    if window_error and not AttendanceRecord.objects.filter(employee=employee, attendance_date=day).exists():
        raise AttendanceError(window_error)
    try:
        with transaction.atomic():
            record, created = AttendanceRecord.objects.get_or_create(
                employee=employee,
                attendance_date=day,
                defaults={
                    'check_in_time': time_now,
                    'is_late': rules.is_late(time_now, org.workday_start, org.grace_minutes),
                },
            )
    except IntegrityError:   # a second request at the same moment
        created = False
    if not created:
        raise AttendanceError('You have already checked in today.')
    return record


def check_out(employee):
    moment = now()
    day, time_now = moment.date(), clock(moment)
    org = employee.user.org
    with transaction.atomic():
        record = (
            AttendanceRecord.objects.select_for_update()
            .filter(employee=employee, attendance_date=day, check_in_time__isnull=False)
            .first()
        )
        if record is None:
            raise AttendanceError('You need to check in before you can check out.')
        if record.check_out_time is not None:
            raise AttendanceError('You have already checked out today.')
        if time_now <= record.check_in_time:
            raise AttendanceError('Check-out time must be later than check-in time.')
        record.check_out_time = time_now
        record.left_early = rules.left_early(time_now, org.workday_end, org.grace_minutes)
        record.save(update_fields=['check_out_time', 'left_early'])
    return record


# ---------- HR ----------

def org_employees(org_id):
    """Users with the Employee role in this organization (they record attendance)."""
    return Employee.objects.filter(
        system_role='Employee', user__org_id=org_id,
    ).select_related('user', 'user__org')


def correct(employee, day, changes):
    """HR sets check_in_time and/or check_out_time for one working day. Creates
    the record when it is missing, and recalculates the flags with the
    organization's current settings."""
    if not rules.is_working_day(day):
        raise AttendanceError(rules.WEEKEND_MESSAGE)
    if day > today():
        raise AttendanceError('Attendance cannot be set for a future date.')
    org = employee.user.org
    with transaction.atomic():
        record = (
            AttendanceRecord.objects.select_for_update()
            .filter(employee=employee, attendance_date=day).first()
        ) or AttendanceRecord(employee=employee, attendance_date=day)
        for field in ('check_in_time', 'check_out_time'):
            if field in changes:
                setattr(record, field, changes[field])
        if record.check_in_time is None:
            raise AttendanceError({'check_in_time': 'Enter the check-in time.'})
        if record.check_out_time is not None and record.check_out_time <= record.check_in_time:
            raise AttendanceError({'check_out_time': 'Check-out time must be later than check-in time.'})
        record.is_late = rules.is_late(record.check_in_time, org.workday_start, org.grace_minutes)
        record.left_early = rules.left_early(record.check_out_time, org.workday_end, org.grace_minutes)
        record.save()
    return record
