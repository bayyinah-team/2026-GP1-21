from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0034_managers_only_in_manager_table'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='manager',
            name='hire_date',
        ),
    ]
