from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('api', '0002_submission_assignid_date_idx')]

    operations = [
        migrations.AddField(
            model_name='timesheetweeklog',
            name='resubmission_requested_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
