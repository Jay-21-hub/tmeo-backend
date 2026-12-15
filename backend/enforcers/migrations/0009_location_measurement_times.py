from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('enforcers', '0008_assigned_area_geofence_state')]

    # Legacy receipt times cannot establish when a GPS fix was captured.
    operations = [
        migrations.AddField(
            model_name='enforcerlocation',
            name='captured_at',
            field=models.DateTimeField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name='enforcerlocation',
            name='signed_off_at',
            field=models.DateTimeField(null=True, blank=True),
        ),
    ]
