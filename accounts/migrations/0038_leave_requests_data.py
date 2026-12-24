"""Second step of the leave request change: requests and leave types saved
before 0037 are prepared for the new rules (0039). Each step is its own
migration because PostgreSQL cannot change a table's structure in the
transaction that changed its rows."""

import django.utils.timezone
from django.db import migrations


def prepare_existing_rows(apps, schema_editor):
    LeaveType = apps.get_model('accounts', 'LeaveType')
    LeaveRequest = apps.get_model('accounts', 'LeaveRequest')

    # Requests saved before this change: fill what the new rules require.
    LeaveRequest.objects.filter(start_date__isnull=True, end_date__isnull=True).delete()
    for request in LeaveRequest.objects.filter(start_date__isnull=True):
        request.start_date = request.end_date
        request.save(update_fields=['start_date'])
    for request in LeaveRequest.objects.filter(end_date__isnull=True):
        request.end_date = request.start_date
        request.save(update_fields=['end_date'])
    for request in LeaveRequest.objects.all():
        if request.end_date < request.start_date:
            request.start_date, request.end_date = request.end_date, request.start_date
        status = (request.status or 'Pending').strip().capitalize()
        request.status = status if status in ('Pending', 'Approved', 'Rejected') else 'Pending'
        if request.submitted_at is None:
            request.submitted_at = django.utils.timezone.now()
        request.save()

    # A leave type belongs to the organization of the people who used it.
    # A type nobody used cannot be placed in an organization, so it is removed.
    for leave_type in LeaveType.objects.all():
        used = LeaveRequest.objects.filter(leave_type=leave_type).select_related('employee__user').first()
        if used is None:
            leave_type.delete()
        else:
            leave_type.org_id = used.employee.user.org_id
            leave_type.save(update_fields=['org'])


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0037_leave_requests'),
    ]

    operations = [
        migrations.RunPython(prepare_existing_rows, migrations.RunPython.noop),
    ]
