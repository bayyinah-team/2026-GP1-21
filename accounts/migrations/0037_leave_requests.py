"""Leave requests (Release 2).

* User.allowed_absence_days is removed: the annual leave entitlement is now
  calculated from the hire date (Saudi Labor Law, art. 109).
* LeaveType belongs to an organization, and one type per organization is the
  annual leave type.
* LeaveRequest follows the data dictionary: dates, status and submission time
  are required, status is Pending / Approved / Rejected and the end date is
  not before the start date.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0036_remove_attendancerecord_status_and_more'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='user',
            name='allowed_absence_days',
        ),
        migrations.AddField(
            model_name='leavetype',
            name='is_annual',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='leavetype',
            name='org',
            field=models.ForeignKey(
                db_column='org_id', null=True, on_delete=django.db.models.deletion.CASCADE,
                related_name='leave_types', to='accounts.organization',
            ),
        ),
    ]
