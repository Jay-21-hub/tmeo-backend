# Generated for TASK-GEO-05 — additive durable verification state.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('enforcers', '0007_operational_area_and_schedule_geofence'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='AssignedAreaGeofenceState',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('boundary_lat', models.FloatField()),
                ('boundary_lng', models.FloatField()),
                ('boundary_radius_m', models.PositiveIntegerField()),
                ('boundary_name', models.CharField(max_length=200)),
                ('outside_verification_count', models.PositiveSmallIntegerField(default=0)),
                ('last_fix_fingerprint', models.CharField(blank=True, default='', max_length=128)),
                ('last_fix_captured_at', models.DateTimeField(blank=True, null=True)),
                ('compliance', models.CharField(default='INSIDE', max_length=48)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('enforcer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='assigned_geofence_states', to=settings.AUTH_USER_MODEL)),
                ('schedule', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='assigned_geofence_state', to='enforcers.enforcerschedule')),
            ],
            options={
                'db_table': 'assigned_area_geofence_states',
                'indexes': [models.Index(fields=['enforcer', 'schedule'], name='idx_agf_enf_sched')],
                'constraints': [models.UniqueConstraint(fields=('enforcer', 'schedule'), name='uniq_assigned_geofence_enforcer_schedule')],
            },
        ),
    ]