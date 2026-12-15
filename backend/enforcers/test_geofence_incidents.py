"""GEO-06: assignment-specific alerts, incident lifecycle and access control."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from threading import Barrier
from unittest import mock

from django.db import connection, connections
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from accounts.models import CustomUser
from notifications.models import Notification
from notifications.visibility import visible_to
from .models import AssignedAreaIncident as Incident, AssignedAreaGeofenceState
from .geofence_incidents import sweep_incidents
from .test_assigned_geofence import CENTER, mk, schedule_with_snapshot


@override_settings(GEOFENCE_ASSIGNED_AREA_ENABLED=True,
                   GEOFENCE_OUTSIDE_STREAK_REQUIRED=3,
                   GEOFENCE_LOCATION_UNAVAILABLE_SECONDS=180)
class IncidentTests(APITestCase):
    def setUp(self):
        self.start = timezone.make_aware(datetime(2026, 12, 14, 10))
        clock = mock.patch('django.utils.timezone.now', return_value=self.start)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        city = mock.patch('enforcers.views.send_geofence_alert')
        self.city = city.start()
        self.addCleanup(city.stop)
        self.admin, self.enforcer, self.other = mk('admin'), mk('enforcer'), mk('enforcer', 2)
        self.schedule = schedule_with_snapshot(self.enforcer, self.start.date(), self.admin,
                                               shift=(time(10), time(17)))
        self.client.force_authenticate(self.enforcer)

    def at(self, seconds):
        return self.start + timedelta(seconds=seconds)

    def post(self, seconds, **changes):
        self.clock.return_value = self.at(seconds)
        payload = {'latitude': CENTER[0] + 0.01, 'longitude': CENTER[1],
                   'accuracy': 5, 'captured_at': self.at(seconds).isoformat(), **changes}
        response = self.client.post(reverse('update_location'), payload, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def notes(self, notif_type):
        return Notification.objects.filter(notif_type=notif_type, related_user=self.enforcer)

    def outside(self):
        return Incident.objects.filter(enforcer=self.enforcer, category=Incident.Category.OUTSIDE)

    def outage(self):
        return Incident.objects.filter(enforcer=self.enforcer, category=Incident.Category.GPS_UNAVAILABLE)

    def confirm(self, start=0):
        for t in (start, start+15, start+30):
            self.post(t)

    def test_initial_non_arrival_inside_city_notifies_admin_and_only_assigned_enforcer(self):
        self.post(0)
        self.post(15)
        self.assertFalse(self.outside().exists())
        self.assertFalse(self.notes(Notification.Type.ENFORCER_OUT_OF_ZONE).exists())
        response = self.post(30)
        self.assertEqual(response['assigned_area_compliance'], 'OUTSIDE_CONFIRMED')
        self.assertIs(response['outside_geofence'], False)
        self.city.assert_not_called()
        incident = self.outside().get()
        self.assertEqual(incident.reason, Incident.Reason.INITIAL_OUTSIDE)
        self.assertEqual(incident.boundary_name, 'Post A')
        self.assertEqual(incident.last_observed_at, self.at(30))
        notes = self.notes(Notification.Type.ENFORCER_OUT_OF_ZONE)
        self.assertEqual(notes.count(), 2)
        self.assertEqual(set(notes.values_list('title', flat=True)), {'Not Yet in Assigned Area'})
        self.assertTrue(notes.filter(visible_to(self.admin.pk, self.admin.role)).exists())
        self.assertTrue(notes.filter(visible_to(self.enforcer.pk, self.enforcer.role), recipient_user=self.enforcer).exists())
        self.assertFalse(notes.filter(visible_to(self.other.pk, self.other.role)).exists())
        # Replayed or further outside fixes cannot produce another episode/notice.
        self.post(35, captured_at=self.at(30).isoformat())
        self.post(45)
        self.assertEqual(notes.count(), 2)
        self.assertEqual(self.outside().count(), 1)
        incident.refresh_from_db()
        self.assertEqual(incident.last_observed_at, self.at(45))

    def test_arrival_then_departure_then_return_creates_two_distinct_incidents(self):
        self.confirm()
        self.post(45, latitude=CENTER[0])
        first = self.outside().get()
        self.assertEqual(first.close_reason, Incident.Closure.INSIDE)
        self.assertEqual(first.closed_at, self.at(45))
        self.assertEqual(set(self.notes(Notification.Type.ENFORCER_IN_ZONE).values_list('title', flat=True)), {'Arrived in Assigned Area'})
        self.confirm(60)
        second = self.outside().get(closed_at__isnull=True)
        self.assertEqual(second.reason, Incident.Reason.AFTER_ENTRY)
        self.assertEqual(self.notes(Notification.Type.ENFORCER_OUT_OF_ZONE).filter(title='Outside Assigned Area').count(), 2)
        self.post(105, latitude=CENTER[0])
        self.post(120, latitude=CENTER[0])
        second.refresh_from_db()
        self.assertEqual(second.close_reason, Incident.Closure.INSIDE)
        self.assertEqual(self.notes(Notification.Type.ENFORCER_IN_ZONE).filter(title='Returned to Assigned Area').count(), 2)
        self.assertEqual(self.outside().count(), 2)

    def test_poor_accuracy_is_not_a_departure_or_return(self):
        self.confirm()
        self.post(45, latitude=CENTER[0], accuracy=100)
        self.post(60, latitude=CENTER[0], accuracy=100)
        self.assertEqual(self.outage().count(), 1)
        self.assertEqual(self.notes(Notification.Type.ENFORCER_GPS_UNAVAILABLE).count(), 2)
        self.assertTrue(self.outside().filter(closed_at__isnull=True).exists())
        self.assertFalse(self.notes(Notification.Type.ENFORCER_IN_ZONE).exists())
        self.post(75, latitude=CENTER[0] + 0.0009, accuracy=20)
        self.assertEqual(self.outage().get().close_reason, Incident.Closure.GPS_RESTORED)
        self.assertEqual(self.notes(Notification.Type.ENFORCER_GPS_RESTORED).count(), 2)
        self.assertTrue(self.outside().filter(closed_at__isnull=True).exists())
        self.post(90, latitude=CENTER[0])
        self.assertEqual(self.outside().get().close_reason, Incident.Closure.INSIDE)

    def test_outdated_and_duplicate_readings_cannot_generate_incident(self):
        self.post(0)
        self.post(15, captured_at=self.at(0).isoformat())
        self.post(30, captured_at=self.at(-200).isoformat())
        self.post(45, latitude=CENTER[0] + 0.0009, accuracy=20)
        self.assertFalse(self.outside().exists())
        self.assertFalse(self.outage().exists())
        self.assertFalse(self.notes(Notification.Type.ENFORCER_OUT_OF_ZONE).exists())

    def test_signoff_closes_without_return_and_preserves_history(self):
        self.confirm()
        self.post(40, latitude=0, longitude=0, sign_off=True)
        self.assertEqual(self.outside().get().close_reason, Incident.Closure.SIGN_OFF)
        self.assertFalse(self.notes(Notification.Type.ENFORCER_IN_ZONE).exists())
        self.post(45, captured_at=self.at(35).isoformat())
        self.assertEqual(self.outside().count(), 1)
        self.confirm(60)
        self.assertEqual(self.outside().count(), 2)

    def test_break_and_reassignment_close_without_fabricating_return(self):
        self.schedule.break_start = time(10, 1)
        self.schedule.break_end = time(10, 2)
        self.schedule.save()
        self.confirm()
        self.post(90)
        self.assertEqual(self.outside().get().close_reason, Incident.Closure.BREAK)
        self.confirm(135)
        second = self.outside().get(closed_at__isnull=True)
        self.schedule.geofence_center_lat += 0.02
        self.schedule.geofence_area_name = 'Post B'
        self.schedule.save()
        self.post(180)
        second.refresh_from_db()
        self.assertEqual(second.close_reason, Incident.Closure.ASSIGNMENT_CHANGED)
        self.assertEqual(second.boundary_name, 'Post A')
        self.assertFalse(self.notes(Notification.Type.ENFORCER_IN_ZONE).exists())
        self.post(195)
        self.post(210)
        self.assertEqual(self.outside().get(closed_at__isnull=True).boundary_name, 'Post B')

    def test_silent_device_warns_once_and_shift_end_closes_without_return(self):
        self.clock.return_value = self.at(179)
        sweep_incidents()
        self.assertFalse(self.outage().exists())
        self.clock.return_value = self.at(180)
        sweep_incidents()
        self.clock.return_value = self.at(240)
        sweep_incidents()
        self.assertEqual(self.outage().count(), 1)
        self.assertIsNone(self.outage().get().last_observed_at)
        self.assertEqual(self.notes(Notification.Type.ENFORCER_GPS_UNAVAILABLE).count(), 2)
        self.assertFalse(self.outside().exists())
        self.post(250, latitude=CENTER[0])
        self.assertEqual(self.outage().get().close_reason, Incident.Closure.GPS_RESTORED)
        self.confirm(265)
        self.clock.return_value = self.at(7*3600+1)
        sweep_incidents()
        self.assertEqual(self.outside().get().close_reason, Incident.Closure.DUTY_ENDED)
        self.assertFalse(self.notes(Notification.Type.ENFORCER_IN_ZONE).exists())

    def test_sweep_does_not_warn_before_shift_or_during_break(self):
        self.schedule.break_start = time(12)
        self.schedule.break_end = time(13)
        self.schedule.save()
        for t in (-600, 2*3600+60, 3*3600+120, 7*3600+60):
            self.clock.return_value = self.at(t)
            sweep_incidents()
        self.assertFalse(self.outage().exists())
        self.assertFalse(self.outside().exists())

    def test_notification_failure_rolls_back_incident_and_streak_for_retry(self):
        self.post(0)
        self.post(15)
        real_create = Notification.objects.create
        def fail_personal(**kw):
            if kw['notif_type'] == Notification.Type.ENFORCER_OUT_OF_ZONE and kw.get('recipient_user'):
                raise RuntimeError('simulated notification write failure')
            return real_create(**kw)
        with mock.patch.object(Notification.objects, 'create', side_effect=fail_personal):
            with self.assertRaises(RuntimeError):
                self.post(30)
        self.assertFalse(self.outside().exists())
        self.assertFalse(self.notes(Notification.Type.ENFORCER_OUT_OF_ZONE).exists())
        self.assertEqual(AssignedAreaGeofenceState.objects.get(schedule=self.schedule).outside_verification_count, 2)
        self.post(30)
        self.assertEqual(self.outside().count(), 1)
        self.assertEqual(self.notes(Notification.Type.ENFORCER_OUT_OF_ZONE).count(), 2)

    def test_history_admin_only_and_filter_validation(self):
        self.confirm()
        url = reverse('assigned_area_incidents')
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_authenticate(self.admin)
        response = self.client.get(url, {'status':'open', 'category':'outside'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['boundary_name'], 'Post A')
        self.assertEqual(self.client.get(url, {'enforcer':'bad'}).status_code, 400)
        self.assertEqual(self.client.post(url, {}, format='json').status_code, 405)

    @override_settings(GEOFENCE_ASSIGNED_AREA_ENABLED=False)
    def test_feature_disabled_no_incidents_or_assigned_area_notices(self):
        self.confirm()
        self.clock.return_value = self.at(240)
        sweep_incidents()
        self.assertFalse(Incident.objects.exists())
        self.assertFalse(self.notes(Notification.Type.ENFORCER_OUT_OF_ZONE).exists())
        self.assertFalse(self.notes(Notification.Type.ENFORCER_GPS_UNAVAILABLE).exists())


@override_settings(GEOFENCE_ASSIGNED_AREA_ENABLED=True, GEOFENCE_OUTSIDE_STREAK_REQUIRED=3)
class IncidentConcurrencyTests(TransactionTestCase):
    def test_concurrent_threshold_request_creates_single_incident_and_pair_of_notices(self):
        if connection.vendor != 'postgresql':
            self.skipTest('Requires PostgreSQL row locks')
        admin, enforcer = mk('admin', 92), mk('enforcer', 92)
        start = timezone.make_aware(datetime(2026, 12, 14, 10))
        schedule = schedule_with_snapshot(enforcer, start.date(), admin)
        url = reverse('update_location')
        def body(t):
            return {'latitude':CENTER[0]+0.01, 'longitude':CENTER[1], 'accuracy':5,
                    'captured_at':t.isoformat()}
        client = APIClient()
        client.force_authenticate(enforcer)
        for seconds in (0, 15):
            now = start + timedelta(seconds=seconds)
            with mock.patch('django.utils.timezone.now', return_value=now):
                self.assertEqual(client.post(url, body(now), format='json').status_code, 200)
        now = start + timedelta(seconds=30)
        barrier = Barrier(2)
        def worker(_):
            try:
                c = APIClient()
                c.force_authenticate(CustomUser.objects.get(pk=enforcer.pk))
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute("SET statement_timeout = '20s'")
                barrier.wait(timeout=10)
                return c.post(url, body(now), format='json').status_code
            finally:
                connections.close_all()
        with mock.patch('django.utils.timezone.now', return_value=now):
            with ThreadPoolExecutor(max_workers=2) as pool:
                codes = list(pool.map(worker, range(2)))
        self.assertEqual(codes, [200, 200])
        self.assertEqual(Incident.objects.filter(schedule=schedule, category=Incident.Category.OUTSIDE).count(), 1)
        self.assertEqual(Notification.objects.filter(related_user=enforcer, notif_type=Notification.Type.ENFORCER_OUT_OF_ZONE).count(), 2)
