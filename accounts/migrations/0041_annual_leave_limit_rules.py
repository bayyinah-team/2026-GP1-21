"""Enforce the annual leave minimums set in 0040 (a separate migration
because PostgreSQL cannot alter a table in the transaction that changed its
rows)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0040_annual_leave_limits'),
    ]

    operations = [
        migrations.AddConstraint(
            model_name='leavetype',
            constraint=models.CheckConstraint(
                condition=models.Q(is_annual=False) | (
                    models.Q(limit_days__gte=21) & models.Q(limit_days_after_five_years__gte=30)
                ),
                name='leavetype_annual_not_below_labor_law',
            ),
        ),
        migrations.AddConstraint(
            model_name='leavetype',
            constraint=models.CheckConstraint(
                condition=models.Q(is_annual=True) | models.Q(limit_days_after_five_years__isnull=True),
                name='leavetype_after_five_years_only_for_annual',
            ),
        ),
    ]
