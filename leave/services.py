"""Leave requests: leave types, balances, submitting, cancelling and reviewing.

Approved requests are read by attendance (the day shows On leave) and by
Smart Task Assignment (the day is not working time), so nothing else has to
be updated when a request is approved."""

from django.db import IntegrityError, transaction

from accounts.models import Employee, LeaveRequest, LeaveType
from attendance.services import today

from . import rules

ANNUAL_LEAVE_NAME = 'Annual leave'
# Pending requests hold their days, so two requests cannot use the same balance.
COUNTED = [LeaveRequest.PENDING, LeaveRequest.APPROVED]


class LeaveError(Exception):
    """A rule was broken; the message is shown to the user (HTTP 400)."""


# ---------- Leave types ----------

def annual_leave_type(org):
    """The organization's annual leave type, created the first time it is needed."""
    leave_type = LeaveType.objects.filter(org=org, is_annual=True).first()
    if leave_type:
        return leave_type
    try:
        with transaction.atomic():
            return LeaveType.objects.create(org=org, is_annual=True, name=ANNUAL_LEAVE_NAME, limit_days=None)
    except IntegrityError:   # created by another request, or HR already used the name
        leave_type = LeaveType.objects.filter(org=org, is_annual=True).first()
        if leave_type:
            return leave_type
        existing = LeaveType.objects.get(org=org, name__iexact=ANNUAL_LEAVE_NAME)
        existing.is_annual, existing.limit_days = True, None
        existing.save(update_fields=['is_annual', 'limit_days'])
        return existing


def leave_types(org):
    annual_leave_type(org)
    return list(LeaveType.objects.filter(org=org).order_by('-is_annual', 'name'))


def type_json(leave_type):
    return {
        'id': leave_type.pk,
        'name': leave_type.name,
        'limit_days': leave_type.limit_days,
        'is_annual': leave_type.is_annual,
    }


def clean_type_fields(org, name, limit_days, leave_type=None):
    """Backlog 59: a name that is not empty and not used in the organization,
    and a yearly limit of 0 days or more."""
    errors = {}
    name = (name or '').strip()
    if not name:
        errors['name'] = 'Enter a leave type name.'
    elif len(name) > 255:
        errors['name'] = 'The name must be 255 characters or fewer.'
    else:
        same = LeaveType.objects.filter(org=org, name__iexact=name)
        if leave_type is not None:
            same = same.exclude(pk=leave_type.pk)
        if same.exists():
            errors['name'] = 'A leave type with this name already exists.'
    if leave_type is None or not leave_type.is_annual:
        if limit_days in (None, ''):
            errors['limit_days'] = 'Enter the yearly limit in days.'
        else:
            try:
                limit_days = int(limit_days)
            except (TypeError, ValueError):
                errors['limit_days'] = 'The yearly limit must be a whole number of days.'
            else:
                if limit_days < 0:
                    errors['limit_days'] = 'The yearly limit cannot be negative.'
                elif limit_days > 366:
                    errors['limit_days'] = 'The yearly limit cannot be more than 366 days.'
    if errors:
        raise LeaveError(errors)
    return name, limit_days


def create_type(org, name, limit_days):
    annual_leave_type(org)
    name, limit_days = clean_type_fields(org, name, limit_days)
    return LeaveType.objects.create(org=org, name=name, limit_days=limit_days)


def update_type(leave_type, changes):
    """The annual leave limit comes from the Labor Law, so only its name can
    change. A new limit applies to requests submitted after the change."""
    if leave_type.is_annual and changes.get('limit_days') not in (None, ''):
        raise LeaveError({'limit_days': 'Annual leave is calculated from the hire date (Saudi Labor Law, art. 109) and has no limit to edit.'})
    name = changes.get('name', leave_type.name)
    limit = changes.get('limit_days', leave_type.limit_days)
    name, limit = clean_type_fields(leave_type.org, name, limit, leave_type)
    leave_type.name = name
    if not leave_type.is_annual:
        leave_type.limit_days = limit
    leave_type.save(update_fields=['name', 'limit_days'])
    return leave_type


# ---------- Balances ----------

def yearly_limit(employee, leave_type, day):
    if leave_type.is_annual:
        return rules.annual_entitlement(employee.hire_date, day)
    return leave_type.limit_days


def used_days(employee, leave_type, year_start, year_end, exclude_id=None):
    """Working days of pending and approved requests of this type inside the
    service year."""
    requests = LeaveRequest.objects.filter(
        employee=employee, leave_type=leave_type, status__in=COUNTED,
        start_date__lte=year_end, end_date__gte=year_start,
    )
    if exclude_id is not None:
        requests = requests.exclude(pk=exclude_id)
    return sum(
        len(rules.leave_working_days(max(r.start_date, year_start), min(r.end_date, year_end)))
        for r in requests
    )


def balance(employee, leave_type, day=None):
    """The yearly limit, used days and remaining days of the service year that
    contains day (today by default)."""
    day = day or today()
    start, end = rules.service_year(employee.hire_date, max(day, employee.hire_date))
    limit = yearly_limit(employee, leave_type, start)
    used = used_days(employee, leave_type, start, end)
    return {
        'leave_type_id': leave_type.pk,
        'leave_type': leave_type.name,
        'is_annual': leave_type.is_annual,
        'year_start': start.isoformat(),
        'year_end': end.isoformat(),
        'limit_days': limit,
        'used_days': used,
        'remaining_days': max(limit - used, 0),
    }


def balances(employee):
    return [balance(employee, leave_type) for leave_type in leave_types(employee.user.org)]


# ---------- Requests ----------

def request_json(request, with_employee=False):
    data = {
        'id': request.pk,
        'leave_type_id': request.leave_type_id,
        'leave_type': request.leave_type.name,
        'start_date': request.start_date.isoformat(),
        'end_date': request.end_date.isoformat(),
        'working_days': len(rules.leave_working_days(request.start_date, request.end_date)),
        'note': request.note or '',
        'status': request.status,
        'submitted_at': request.submitted_at.isoformat(),
    }
    if with_employee:
        user = request.employee.user
        data.update({
            'employee_id': request.employee_id,
            'employee_name': user.display_name,
            'job_title': user.job_title or '',
        })
    return data


def submit(employee, leave_type_id, start, end, note=''):
    """Backlog 60. The request is saved as Pending when the dates are valid,
    it has at least one working day, it does not overlap another pending or
    approved request of the employee, and it fits the remaining balance of
    each service year it covers."""
    errors = {}
    leave_type = LeaveType.objects.filter(pk=leave_type_id, org_id=employee.user.org_id).first()
    if leave_type is None:
        errors['leave_type_id'] = 'Choose a leave type.'
    if start is None:
        errors['start_date'] = 'Enter the start date.'
    if end is None:
        errors['end_date'] = 'Enter the end date.'
    note = (note or '').strip()
    if len(note) > rules.NOTE_MAX_LENGTH:
        errors['note'] = f'The note must be {rules.NOTE_MAX_LENGTH} characters or fewer.'
    if errors:
        raise LeaveError(errors)
    if end < start:
        raise LeaveError({'end_date': 'The end date cannot be before the start date.'})
    if start < employee.hire_date:
        raise LeaveError({'start_date': 'Leave cannot start before your hire date.'})
    days = rules.leave_working_days(start, end)
    if not days:
        raise LeaveError({'end_date': 'The period has no working days (Sunday to Thursday).'})

    with transaction.atomic():
        # One request at a time per employee, so two requests cannot share a balance.
        Employee.objects.select_for_update().filter(pk=employee.pk).first()
        clash = LeaveRequest.objects.filter(
            employee=employee, status__in=COUNTED, start_date__lte=end, end_date__gte=start,
        ).order_by('start_date').first()
        if clash:
            raise LeaveError(
                f'This period overlaps your {clash.status.lower()} {clash.leave_type.name.lower()} request '
                f'from {clash.start_date:%d %b %Y} to {clash.end_date:%d %b %Y}.'
            )
        for year_start, year_days in rules.days_by_service_year(employee.hire_date, days).items():
            year_end = rules.service_year(employee.hire_date, year_start)[1]
            limit = yearly_limit(employee, leave_type, year_start)
            remaining = max(limit - used_days(employee, leave_type, year_start, year_end), 0)
            if len(year_days) > remaining:
                raise LeaveError(
                    f'This request needs {len(year_days)} working day(s) of {leave_type.name.lower()}, '
                    f'but you have {remaining} left for the year that starts on {year_start:%d %b %Y}.'
                )
        return LeaveRequest.objects.create(
            employee=employee, leave_type=leave_type, start_date=start, end_date=end,
            note=note or None, status=LeaveRequest.PENDING,
        )


def cancel(employee, request_id):
    """The employee withdraws a request that has not been reviewed yet."""
    with transaction.atomic():
        request = LeaveRequest.objects.select_for_update().filter(pk=request_id, employee=employee).first()
        if request is None:
            raise LookupError('This leave request was not found.')
        if request.status != LeaveRequest.PENDING:
            raise LeaveError('Only a pending request can be cancelled.')
        request.delete()


def team_requests(manager):
    return (
        LeaveRequest.objects.filter(employee__manager=manager)
        .select_related('employee__user', 'leave_type')
        .order_by('start_date', 'pk')
    )


def team_absences(manager, request):
    """Other people of the same team with pending or approved leave in the
    same period, so the manager can see who else is away."""
    others = (
        LeaveRequest.objects.filter(
            employee__manager=manager, status__in=COUNTED,
            start_date__lte=request.end_date, end_date__gte=request.start_date,
        )
        .exclude(employee=request.employee)
        .select_related('employee__user', 'leave_type')
        .order_by('start_date')
    )
    return [
        {
            'employee_name': other.employee.user.display_name,
            'leave_type': other.leave_type.name,
            'start_date': other.start_date.isoformat(),
            'end_date': other.end_date.isoformat(),
            'status': other.status,
        }
        for other in others
    ]


def review(manager, request_id, decision):
    """Backlog 62. The manager of the employee approves or rejects a pending
    request; the decision always stays with the manager."""
    if decision not in ('approve', 'reject'):
        raise LeaveError({'decision': 'Choose approve or reject.'})
    with transaction.atomic():
        request = (
            LeaveRequest.objects.select_for_update()
            .filter(pk=request_id, employee__manager=manager).first()
        )
        if request is None:
            raise LookupError('This leave request is not from your team.')
        if request.status != LeaveRequest.PENDING:
            raise LeaveError(f'This request has already been {request.status.lower()}.')
        request.status = LeaveRequest.APPROVED if decision == 'approve' else LeaveRequest.REJECTED
        request.save(update_fields=['status'])
    return request
