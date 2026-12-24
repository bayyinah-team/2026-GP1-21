"""HR can raise the annual leave days of its organization (Saudi Labor Law,
art. 109 sets minimums of 21 days, and 30 days after five years of service).
Existing annual leave types get the legal minimums."""

from django.db import migrations, models


def set_legal_minimums(apps, schema_editor):
    LeaveType = apps.get_model('accounts', 'LeaveType')
    LeaveType.objects.filter(is_annual=True).update(limit_days=21, limit_days_after_five_years=30)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0039_leave_request_rules'),
    ]

    operations = [
        migrations.AddField(
            model_name='leavetype',
            name='limit_days_after_five_years',
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.RunPython(set_legal_minimums, migrations.RunPython.noop),
    ]
