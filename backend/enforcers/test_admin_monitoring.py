from datetime import datetime, time, timedelta
from unittest.mock import patch
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from django.core.management import call_command, CommandError
from rest_framework.test import APITestCase
from .test_assigned_geofence import CENTER, mk, schedule_with_snapshot
from .models import EnforcerLocation


@override_settings(GEOFENCE_ASSIGNED_AREA_ENABLED=True, GEOFENCE_OUTSIDE_STREAK_REQUIRED=3)
class AdminMonitoringTests(APITestCase):
    def setUp(self):
        self.now = timezone.make_aware(datetime(2026, 12, 15, 10))
        clock = patch('django.utils.timezone.now', return_value=self.now)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.admin, self.enforcer = mk('admin'), mk('enforcer')
        self.schedule = schedule_with_snapshot(self.enforcer, self.now.date(), self.admin, shift=(time(10), time(17)))
        self.client.force_authenticate(self.admin)

    def row(self):
        response = self.client.get(reverse('assigned_area_monitoring'))
        self.assertEqual(response.status_code, 200, response.data)
        return response.data['results'][0]

    def test_no_fix_on_duty_is_not_outside(self):
        row = self.row()
        self.assertEqual(row['status'], 'on_duty')
        self.assertEqual(row['gps_presence'], 'not_reporting')
        self.assertEqual(row['assigned_area_compliance'], 'LOCATION_UNAVAILABLE')
        self.assertIsNone(row['latitude'])
        self.assertEqual(row['boundary']['name'], 'Post A')

    def test_confirmed_initial_outside_and_expiry(self):
        self.client.force_authenticate(self.enforcer)
        for seconds in (0, 15, 30):
            self.clock.return_value = self.now + timedelta(seconds=seconds)
            response = self.client.post(reverse('update_location'), dict(latitude=CENTER[0]+0.01, longitude=CENTER[1], accuracy=5, captured_at=self.clock.return_value.isoformat()), format='json')
            self.assertEqual(response.status_code, 200, response.data)
        self.client.force_authenticate(self.admin)
        row = self.row()
        self.assertEqual(row['gps_presence'], 'reporting')
        self.assertEqual(row['assigned_area_compliance'], 'OUTSIDE_CONFIRMED')
        self.assertEqual(row['incident_reason'], 'initial_outside')
        self.clock.return_value = self.now + timedelta(seconds=300)
        row = self.row()
        self.assertEqual(row['gps_presence'], 'not_reporting')
        self.assertEqual(row['assigned_area_compliance'], 'LOCATION_UNAVAILABLE')
        self.assertIsNone(row['latitude'])

    def test_off_duty_and_signoff_have_no_live_marker(self):
        EnforcerLocation.objects.create(enforcer=self.enforcer, latitude=CENTER[0], longitude=CENTER[1], captured_at=self.now, signed_off_at=self.now)
        self.assertEqual(self.row()['gps_presence'], 'not_reporting')
        self.clock.return_value = self.now + timedelta(hours=8)
        self.assertEqual(self.row()['gps_presence'], 'not_expected')
        self.assertIsNone(self.row()['latitude'])

    def test_enforcer_cannot_access_admin_feed(self):
        self.client.force_authenticate(self.enforcer)
        self.assertEqual(self.client.get(reverse('assigned_area_monitoring')).status_code, 403)

    @override_settings(GEOFENCE_ASSIGNED_AREA_ENABLED=False)
    def test_disabled_feature_has_no_boundary(self):
        row = self.row()
        self.assertIsNone(row['boundary'])
        self.assertEqual(row['assigned_area_compliance'], 'NOT_APPLICABLE')

    def test_worker_single_run_and_invalid_interval(self):
        with patch('enforcers.management.commands.sweep_geofence_incidents.sweep_incidents', return_value=1) as sweep:
            call_command('sweep_geofence_incidents')
            sweep.assert_called_once()
            with self.assertRaises(CommandError):
                call_command('sweep_geofence_incidents', interval=1)
