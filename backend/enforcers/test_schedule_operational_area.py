"""
TASK-GEO-04 — scheduling ↔ operational area integration.

Run:  python manage.py test enforcers.test_schedule_operational_area --settings=core.test_settings
"""
from datetime import date, time, timedelta
from unittest import mock

from audit.models import AuditLog
from django.db import transaction
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from accounts.models import CustomUser
from enforcers.models import EnforcerSchedule, OperationalArea
from enforcers.test_schedule_notifications import CommitClient, mk, day

BULK = '/api/enforcers/schedules/bulk-assign/'
LIST = '/api/enforcers/schedules/'


def _area(admin, name='Perez Park', lat=13.9373, lng=121.6144, radius=100, active=True):
    a = OperationalArea.objects.create(
        name=name, description='Test post', latitude=lat, longitude=lng,
        radius_meters=radius, is_active=active, created_by=admin, updated_by=admin,
    )
    return a


def _bulk_body(enforcers, dates, area_id, **extra):
    body = {
        'enforcer_ids': [e.id for e in enforcers],
        'dates': [str(d) for d in dates],
        'shift_start': '08:00:00',
        'shift_end': '17:00:00',
        'break_start': '12:00:00',
        'break_end': '13:00:00',
        'operational_area_id': area_id,
        'notes': '',
    }
    body.update(extra)
    return body


class ScheduleOperationalAreaBase(APITestCase):
    def setUp(self):
        self.admin = mk(1, 'admin')
        self.enf_a = mk(1, 'enforcer')
        self.enf_b = mk(2, 'enforcer')
        self.staff = mk(1, 'staff')
        self.area = _area(self.admin)
        self.client.force_authenticate(self.admin)
        self.d1 = day(1)
        self.d2 = day(2)


class CreateAndSnapshotTests(ScheduleOperationalAreaBase):
    def test_create_schedule_with_active_area_and_snapshot(self):
        res = self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], self.area.id), format='json')
        self.assertEqual(res.status_code, 201, res.content)
        sched = EnforcerSchedule.objects.get(enforcer=self.enf_a, date=self.d1)
        self.assertEqual(sched.operational_area_id, self.area.id)
        self.assertEqual(sched.assigned_area, 'Perez Park')
        self.assertEqual(sched.geofence_center_lat, 13.9373)
        self.assertEqual(sched.geofence_radius_meters, 100)
        self.assertTrue(sched.has_valid_geofence_snapshot())

    def test_reject_nonexistent_area(self):
        res = self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], 999999), format='json')
        self.assertEqual(res.status_code, 400)

    def test_reject_inactive_area(self):
        inactive = _area(self.admin, name='Closed Post', active=False)
        res = self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], inactive.id), format='json')
        self.assertEqual(res.status_code, 400)

    def test_reject_missing_operational_area_id(self):
        body = _bulk_body([self.enf_a], [self.d1], self.area.id)
        del body['operational_area_id']
        res = self.client.post(BULK, body, format='json')
        self.assertEqual(res.status_code, 400)

    def test_reject_invalid_boundary_radius(self):
        bad = _area(self.admin, name='Bad R', radius=10)
        res = self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], bad.id), format='json')
        self.assertEqual(res.status_code, 400)

    def test_reject_client_snapshot_tampering(self):
        body = _bulk_body([self.enf_a], [self.d1], self.area.id)
        body['geofence_radius_meters'] = 9999
        res = self.client.post(BULK, body, format='json')
        self.assertEqual(res.status_code, 400)

    def test_legacy_schedule_unchanged_in_db(self):
        legacy = EnforcerSchedule.objects.create(
            enforcer=self.enf_a, date=self.d1,
            shift_start=time(8, 0), shift_end=time(17, 0),
            assigned_area='Legacy Text Only',
            created_by=self.admin,
        )
        legacy.refresh_from_db()
        self.assertIsNone(legacy.operational_area_id)
        self.assertFalse(legacy.has_valid_geofence_snapshot())

    def test_master_area_edit_does_not_rewrite_existing_snapshot(self):
        self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], self.area.id), format='json')
        sched = EnforcerSchedule.objects.get(enforcer=self.enf_a, date=self.d1)
        self.area.radius_meters = 250
        self.area.save(update_fields=['radius_meters'])
        sched.refresh_from_db()
        self.assertEqual(sched.geofence_radius_meters, 100)

    def test_unrelated_patch_does_not_refresh_snapshot(self):
        self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], self.area.id), format='json')
        sched = EnforcerSchedule.objects.get(enforcer=self.enf_a, date=self.d1)
        self.area.radius_meters = 250
        self.area.save(update_fields=['radius_meters'])
        url = f'/api/enforcers/schedules/{sched.id}/'
        res = self.client.patch(url, {'notes': 'Break at gate B'}, format='json')
        self.assertEqual(res.status_code, 200)
        sched.refresh_from_db()
        self.assertEqual(sched.geofence_radius_meters, 100)
        self.assertEqual(sched.notes, 'Break at gate B')

    def test_explicit_reassignment_updates_snapshot(self):
        self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], self.area.id), format='json')
        sched = EnforcerSchedule.objects.get(enforcer=self.enf_a, date=self.d1)
        other = _area(self.admin, name='Port Area', lat=13.92, lng=121.60, radius=200)
        url = f'/api/enforcers/schedules/{sched.id}/'
        res = self.client.patch(url, {'operational_area_id': other.id}, format='json')
        self.assertEqual(res.status_code, 200)
        sched.refresh_from_db()
        self.assertEqual(sched.operational_area_id, other.id)
        self.assertEqual(sched.geofence_radius_meters, 200)
        self.assertEqual(sched.assigned_area, 'Port Area')


class DuplicateAndConcurrencyTests(ScheduleOperationalAreaBase):
    def test_duplicate_enforcer_date_returns_409(self):
        self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], self.area.id), format='json')
        res = self.client.post(BULK, _bulk_body([self.enf_a, self.enf_b], [self.d1], self.area.id), format='json')
        self.assertEqual(res.status_code, 409)
        self.assertEqual(EnforcerSchedule.objects.filter(enforcer=self.enf_a, date=self.d1).count(), 1)

    def test_two_enforcers_same_area_allowed(self):
        res = self.client.post(
            BULK, _bulk_body([self.enf_a, self.enf_b], [self.d1], self.area.id), format='json',
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(EnforcerSchedule.objects.filter(date=self.d1, operational_area=self.area).count(), 2)

    def test_non_admin_forbidden(self):
        self.client.force_authenticate(self.enf_a)
        res = self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], self.area.id), format='json')
        self.assertEqual(res.status_code, 403)


class DutyAndNotificationRegression(ScheduleOperationalAreaBase):
    def setUp(self):
        super().setUp()
        self.client = CommitClient()
        self.client.case = self
        self.client.force_authenticate(self.admin)

    def test_notifications_still_fire_on_bulk_assign(self):
        from notifications.models import Notification
        res = self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], self.area.id), format='json')
        self.assertEqual(res.status_code, 201)
        n = Notification.objects.filter(recipient_user=self.enf_a, notif_type='duty_assigned').first()
        self.assertIsNotNone(n)
        self.assertIn('Perez Park', n.message)

    def test_audit_log_on_bulk_assign(self):
        before = AuditLog.objects.filter(module='Enforcers', action='CREATE').count()
        res = self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], self.area.id), format='json')
        self.assertEqual(res.status_code, 201)
        self.assertGreater(AuditLog.objects.filter(module='Enforcers', action='CREATE').count(), before)


class BulkTransactionTests(TransactionTestCase):
    """Rollback leaves no partial schedules when area validation fails mid-flight."""

    def setUp(self):
        self.admin = mk(9, 'admin')
        self.enf = mk(9, 'enforcer')
        self.area = _area(self.admin)
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def test_bulk_writes_are_atomic_per_request(self):
        body = _bulk_body([self.enf], [day(3), day(4)], self.area.id)
        self.client.raise_request_exception = False
        with mock.patch(
            'enforcers.views.EnforcerSchedule.objects.update_or_create',
            side_effect=[(mock.Mock(), True), Exception('boom')],
        ):
            res = self.client.post(BULK, body, format='json')
        self.assertGreaterEqual(res.status_code, 500)
        self.assertEqual(EnforcerSchedule.objects.filter(enforcer=self.enf).count(), 0)

class ScheduleIntegrityRegressionTests(ScheduleOperationalAreaBase):
    def test_break_outside_shift_rejected(self):
        body = _bulk_body([self.enf_a], [self.d1], self.area.id, break_end='18:00:00')
        self.assertEqual(self.client.post(BULK, body, format='json').status_code, 400)
        self.assertFalse(EnforcerSchedule.objects.filter(enforcer=self.enf_a).exists())

    def test_other_enforcer_cannot_read_schedule(self):
        self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], self.area.id), format='json')
        schedule = EnforcerSchedule.objects.get(enforcer=self.enf_a, date=self.d1)
        self.client.force_authenticate(self.enf_b)
        self.assertEqual(self.client.get(f'/api/enforcers/schedules/{schedule.pk}/').status_code, 403)

    def test_past_schedule_cannot_be_changed_or_deleted(self):
        schedule = EnforcerSchedule.objects.create(enforcer=self.enf_a,
            date=timezone.localdate()-timedelta(days=1), shift_start=time(8), shift_end=time(17),
            assigned_area='Historical', created_by=self.admin)
        url = f'/api/enforcers/schedules/{schedule.pk}/'
        self.assertEqual(self.client.patch(url, {'notes': 'changed'}, format='json').status_code, 409)
        self.assertEqual(self.client.delete(url).status_code, 409)
        self.assertTrue(EnforcerSchedule.objects.filter(pk=schedule.pk).exists())

    def test_single_create_conflict_does_not_replace(self):
        self.client.post(BULK, _bulk_body([self.enf_a], [self.d1], self.area.id), format='json')
        body = {'enforcer': self.enf_a.pk, 'date': str(self.d1), 'shift_start': '09:00',
                'shift_end': '16:00', 'operational_area_id': self.area.pk}
        self.assertEqual(self.client.post(LIST, body, format='json').status_code, 409)
        self.assertEqual(EnforcerSchedule.objects.get(enforcer=self.enf_a, date=self.d1).shift_start, time(8))
