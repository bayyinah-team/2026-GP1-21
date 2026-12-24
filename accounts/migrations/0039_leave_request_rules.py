"""Last step of the leave request change: the rows were prepared in
0038, so the new rules can now be enforced. Kept in a separate
migration because PostgreSQL cannot alter a table in the same transaction
that changed its rows."""

import django.db.models.deletion
import django.db.models.functions.text
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0038_leave_requests_data'),
    ]

    operations = [
        migrations.AlterField(
            model_name='leavetype',
            name='org',
            field=models.ForeignKey(
                db_column='org_id', on_delete=django.db.models.deletion.CASCADE,
                related_name='leave_types', to='accounts.organization',
            ),
        ),
        migrations.AlterField(
            model_name='leaverequest',
            name='start_date',
            field=models.DateField(),
        ),
        migrations.AlterField(
            model_name='leaverequest',
            name='end_date',
            field=models.DateField(),
        ),
        migrations.AlterField(
            model_name='leaverequest',
            name='status',
            field=models.CharField(
                choices=[('Pending', 'Pending'), ('Approved', 'Approved'), ('Rejected', 'Rejected')],
                default='Pending', max_length=50,
            ),
        ),
        migrations.AlterField(
            model_name='leaverequest',
            name='submitted_at',
            field=models.DateTimeField(default=django.utils.timezone.now),
        ),
        migrations.AddConstraint(
            model_name='leavetype',
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower('name'), 'org',
                name='leavetype_unique_name_per_org',
            ),
        ),
        migrations.AddConstraint(
            model_name='leavetype',
            constraint=models.UniqueConstraint(
                condition=models.Q(is_annual=True), fields=('org',),
                name='leavetype_one_annual_per_org',
            ),
        ),
        migrations.AddConstraint(
            model_name='leavetype',
            constraint=models.CheckConstraint(
                condition=models.Q(limit_days__gte=0) | models.Q(limit_days__isnull=True),
                name='leavetype_limit_days_not_negative',
            ),
        ),
        migrations.AddConstraint(
            model_name='leaverequest',
            constraint=models.CheckConstraint(
                condition=models.Q(end_date__gte=models.F('start_date')),
                name='leaverequest_end_not_before_start',
            ),
        ),
    ]
