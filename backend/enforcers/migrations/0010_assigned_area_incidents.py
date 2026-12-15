from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('enforcers', '0009_location_measurement_times'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField(
            model_name='assignedareageofencestate', name='has_verified_entry',
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name='AssignedAreaIncident',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('schedule_reference', models.PositiveBigIntegerField(editable=False)),
                ('schedule_date', models.DateField(editable=False)),
                ('enforcer_name', models.CharField(max_length=150, editable=False)),
                ('enforcer_id_number', models.CharField(max_length=50, editable=False)),
                ('boundary_name', models.CharField(max_length=200, editable=False)),
                ('boundary_lat', models.FloatField(editable=False)),
                ('boundary_lng', models.FloatField(editable=False)),
                ('boundary_radius_m', models.PositiveIntegerField(editable=False)),
                ('category', models.CharField(max_length=24, choices=[('outside', 'Outside assigned area'), ('gps_unavailable', 'GPS unavailable')])),
                ('reason', models.CharField(max_length=24, choices=[('initial_outside', 'Not yet in assigned area'), ('after_entry', 'Outside after verified entry'), ('unavailable', 'Reliable GPS unavailable')])),
                ('opened_at', models.DateTimeField()),
                ('last_observed_at', models.DateTimeField(null=True, blank=True)),
                ('closed_at', models.DateTimeField(null=True, blank=True)),
                ('close_reason', models.CharField(max_length=24, choices=[('inside', 'Verified inside'), ('gps_restored', 'Reliable GPS restored'), ('break', 'Break / duty interruption'), ('duty_ended', 'Duty ended or schedule removed'), ('assignment_changed', 'Assignment changed'), ('sign_off', 'Tracking signed off')], blank=True, default='')),
                ('enforcer', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='assigned_area_incidents', to=settings.AUTH_USER_MODEL)),
                ('schedule', models.ForeignKey(on_delete=django.db.models.deletion.SET_NULL, null=True, blank=True, related_name='geofence_incidents', to='enforcers.enforcerschedule')),
            ],
            options={
                'db_table': 'assigned_area_incidents',
                'ordering': ['-opened_at', '-pk'],
                'constraints': [models.UniqueConstraint(fields=('schedule_reference', 'category'), condition=models.Q(closed_at__isnull=True), name='uniq_open_assigned_incident')],
                'indexes': [models.Index(fields=['enforcer', 'closed_at'], name='idx_agf_incident_open')],
            },
        ),
    ]
