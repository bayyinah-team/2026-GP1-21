# Managers are stored only in the manager table (as in the ER diagram).
# Before this migration a manager had a row in the manager table AND a row in
# the employee table (system_role='Manager'). This migration moves the hire
# date onto the manager row and removes the manager's employee row.

from django.db import migrations, models


def move_managers(apps, schema_editor):
    Employee = apps.get_model('accounts', 'Employee')
    Manager = apps.get_model('accounts', 'Manager')
    Task = apps.get_model('accounts', 'Task')
    Goal = apps.get_model('accounts', 'Goal')
    LeaveRequest = apps.get_model('accounts', 'LeaveRequest')
    BurnoutSurvey = apps.get_model('accounts', 'BurnoutSurvey')
    BurnoutPrediction = apps.get_model('accounts', 'BurnoutPrediction')

    manager_rows = Employee.objects.filter(system_role='Manager')
    for row in manager_rows:
        manager, created = Manager.objects.get_or_create(
            user_id=row.user_id, defaults={'hire_date': row.hire_date},
        )
        if not created:
            manager.hire_date = row.hire_date
            manager.save(update_fields=['hire_date'])

    # Employee-only data (tasks, goals, leave, surveys) never applies to a
    # manager. Any such rows left on a manager's employee row are removed so
    # the employee row can be deleted. Skills, attendance and meetings are
    # removed with it (on_delete=CASCADE).
    ids = list(manager_rows.values_list('user_id', flat=True))
    Task.objects.filter(employee_id__in=ids).delete()
    Goal.objects.filter(employee_id__in=ids).delete()
    LeaveRequest.objects.filter(employee_id__in=ids).delete()
    BurnoutPrediction.objects.filter(employee_id__in=ids).delete()
    BurnoutSurvey.objects.filter(employee_id__in=ids).delete()
    manager_rows.delete()

    # A manager row that never had an employee row gets the creation day as a
    # placeholder hire date (HR can correct it on the Team page).
    from django.utils import timezone
    Manager.objects.filter(hire_date__isnull=True).update(hire_date=timezone.localdate())


def restore_manager_employee_rows(apps, schema_editor):
    Employee = apps.get_model('accounts', 'Employee')
    Manager = apps.get_model('accounts', 'Manager')
    for manager in Manager.objects.all():
        Employee.objects.get_or_create(
            user_id=manager.user_id,
            defaults={'system_role': 'Manager', 'hire_date': manager.hire_date},
        )


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0033_prediction_survey_missing'),
    ]

    operations = [
        migrations.AddField(
            model_name='manager',
            name='hire_date',
            field=models.DateField(null=True),
        ),
        migrations.RunPython(move_managers, restore_manager_employee_rows),
        migrations.AlterField(
            model_name='manager',
            name='hire_date',
            field=models.DateField(),
        ),
        migrations.AlterField(
            model_name='employee',
            name='system_role',
            field=models.CharField(
                choices=[('HR', 'HR Professional'), ('Employee', 'Employee')],
                max_length=100,
            ),
        ),
    ]
