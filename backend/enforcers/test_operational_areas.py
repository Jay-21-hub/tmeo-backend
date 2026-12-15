"""
Operational areas (TASK-GEO-02) — admin API and schedule snapshot foundation.

Run:  python manage.py test enforcers.test_operational_areas --settings=core.test_settings
"""
from datetime import date, time

from audit.models import AuditLog
from django.urls import reverse
from rest_framework.test import APITestCase

from accounts.models import CustomUser
from enforcers.models import EnforcerSchedule, OperationalArea
from enforcers.operational_area_serializers import OperationalAreaWriteSerializer


LIST_URL = '/api/enforcers/operational-areas/'


def detail_url(pk):
    return f'{LIST_URL}{pk}/'


def activate_url(pk):
    return f'{LIST_URL}{pk}/activate/'


def deactivate_url(pk):
    return f'{LIST_URL}{pk}/deactivate/'


class OperationalAreaAPITests(APITestCase):

    def setUp(self):
        self.admin = CustomUser.objects.create_user(
            email='admin.oparea@example.com',
            password='TestPass123!',
            full_name='Admin OpArea',
            id_number='2026-ADM-7701',
            role=CustomUser.Role.ADMIN,
        )
        self.staff = CustomUser.objects.create_user(
            email='staff.oparea@example.com',
            password='TestPass123!',
            full_name='Staff OpArea',
            id_number='2026-STF-7702',
            role=CustomUser.Role.STAFF,
        )
        self.enforcer = CustomUser.objects.create_user(
            email='enf.oparea@example.com',
            password='TestPass123!',
            full_name='Enforcer OpArea',
            id_number='2026-ENF-7703',
            role=CustomUser.Role.ENFORCER,
        )
        self.payload = {
            'name': '  Perez   Park  ',
            'description': 'Main post',
            'latitude': 13.9373,
            'longitude': 121.6144,
        }

    def test_create_success_and_default_radius(self):
        res = self.client.post(LIST_URL, self.payload, format='json')
        self.assertIn(res.status_code, (401, 403))
        self.client.force_authenticate(self.admin)
        res = self.client.post(LIST_URL, self.payload, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        data = res.json()
        self.assertEqual(data['name'], 'Perez Park')
        self.assertEqual(data['radius_meters'], 100)
        self.assertTrue(data['is_active'])
        self.assertTrue(AuditLog.objects.filter(module='Operational Areas', action='CREATE').exists())

    def test_blank_name_rejected(self):
        self.client.force_authenticate(self.admin)
        res = self.client.post(LIST_URL, {**self.payload, 'name': '   '}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('name', res.json())

    def test_duplicate_active_name_case_insensitive(self):
        self.client.force_authenticate(self.admin)
        self.client.post(LIST_URL, self.payload, format='json')
        res = self.client.post(
            LIST_URL,
            {**self.payload, 'name': 'perez park', 'latitude': 13.94, 'longitude': 121.62},
            format='json',
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn('name', res.json())

    def test_invalid_latitude_longitude_radius(self):
        self.client.force_authenticate(self.admin)
        self.assertEqual(
            self.client.post(LIST_URL, {**self.payload, 'latitude': 95}, format='json').status_code,
            400,
        )
        self.assertEqual(
            self.client.post(LIST_URL, {**self.payload, 'longitude': 200}, format='json').status_code,
            400,
        )
        self.assertEqual(
            self.client.post(LIST_URL, {**self.payload, 'radius_meters': 10}, format='json').status_code,
            400,
        )
        self.assertEqual(
            self.client.post(LIST_URL, {**self.payload, 'radius_meters': 9000}, format='json').status_code,
            400,
        )

    def test_nan_and_infinity_rejected_at_serializer(self):
        for lat in (float('nan'), float('inf'), float('-inf')):
            ser = OperationalAreaWriteSerializer(data={
                'name': 'Bad Coords', 'latitude': lat, 'longitude': 121.0, 'radius_meters': 100,
            })
            self.assertFalse(ser.is_valid(), lat)
            self.assertIn('latitude', ser.errors)

    def test_update_audited(self):
        self.client.force_authenticate(self.admin)
        pk = self.client.post(LIST_URL, self.payload, format='json').json()['id']
        res = self.client.patch(detail_url(pk), {'radius_meters': 150}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['radius_meters'], 150)
        log = AuditLog.objects.filter(module='Operational Areas', action='UPDATE').latest('timestamp')
        self.assertIn('radius_meters', str(log.changes))

    def test_deactivate_and_activate(self):
        self.client.force_authenticate(self.admin)
        pk = self.client.post(LIST_URL, self.payload, format='json').json()['id']
        res = self.client.post(deactivate_url(pk))
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()['is_active'])
        self.assertTrue(
            AuditLog.objects.filter(module='Operational Areas', details__event='DEACTIVATED').exists()
        )
        res = self.client.post(activate_url(pk))
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()['is_active'])

    def test_active_only_listing(self):
        self.client.force_authenticate(self.admin)
        pk = self.client.post(LIST_URL, self.payload, format='json').json()['id']
        self.client.post(
            LIST_URL,
            {'name': 'Inactive Post', 'latitude': 13.93, 'longitude': 121.61},
            format='json',
        )
        self.client.post(deactivate_url(pk))
        active = self.client.get(f'{LIST_URL}?active=1').json()
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]['name'], 'Inactive Post')

    def test_search_filters_by_name(self):
        self.client.force_authenticate(self.admin)
        self.client.post(LIST_URL, self.payload, format='json')
        self.client.post(
            LIST_URL,
            {'name': 'Lucena Port', 'latitude': 13.92, 'longitude': 121.60},
            format='json',
        )
        matches = self.client.get(f'{LIST_URL}?search=perez').json()
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]['name'], 'Perez Park')
        self.assertEqual(self.client.get(f'{LIST_URL}?search=port').json()[0]['name'], 'Lucena Port')

    def test_unauthorized_roles(self):
        for user in (self.staff, self.enforcer):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(LIST_URL).status_code, 403)
            self.assertEqual(self.client.post(LIST_URL, self.payload, format='json').status_code, 403)

    def test_public_access_rejected(self):
        self.client.force_authenticate(user=None)
        self.assertIn(self.client.get(LIST_URL).status_code, (401, 403))

    def test_deactivate_preserves_schedule_reference(self):
        self.client.force_authenticate(self.admin)
        area = OperationalArea.objects.create(
            name='Quezon Ave Post',
            latitude=13.94,
            longitude=121.62,
            radius_meters=100,
            created_by=self.admin,
            updated_by=self.admin,
        )
        sched = EnforcerSchedule.objects.create(
            enforcer=self.enforcer,
            date=date(2026, 6, 1),
            shift_start=time(8, 0),
            shift_end=time(17, 0),
            assigned_area='Quezon Ave Post',
            operational_area=area,
            geofence_center_lat=13.94,
            geofence_center_lng=121.62,
            geofence_radius_meters=100,
            geofence_area_name='Quezon Ave Post',
            created_by=self.admin,
        )
        res = self.client.post(deactivate_url(area.pk))
        self.assertEqual(res.status_code, 200)
        sched.refresh_from_db()
        self.assertEqual(sched.operational_area_id, area.pk)
        self.assertEqual(sched.assigned_area, 'Quezon Ave Post')
        self.assertTrue(sched.has_valid_geofence_snapshot())


class ScheduleSnapshotFoundationTests(APITestCase):

    def setUp(self):
        self.admin = CustomUser.objects.create_user(
            email='admin.snap@example.com',
            password='TestPass123!',
            full_name='Admin Snap',
            id_number='2026-ADM-7704',
            role=CustomUser.Role.ADMIN,
        )
        self.enforcer = CustomUser.objects.create_user(
            email='enf.snap@example.com',
            password='TestPass123!',
            full_name='Enforcer Snap',
            id_number='2026-ENF-7705',
            role=CustomUser.Role.ENFORCER,
        )

    def test_legacy_schedule_null_geofence_fields(self):
        sched = EnforcerSchedule.objects.create(
            enforcer=self.enforcer,
            date=date(2026, 5, 1),
            shift_start=time(8, 0),
            shift_end=time(17, 0),
            assigned_area='Legacy Text Only',
            created_by=self.admin,
        )
        self.assertIsNone(sched.operational_area_id)
        self.assertIsNone(sched.geofence_center_lat)
        self.assertFalse(sched.has_valid_geofence_snapshot())

    def test_incomplete_snapshot_not_valid(self):
        sched = EnforcerSchedule.objects.create(
            enforcer=self.enforcer,
            date=date(2026, 5, 2),
            shift_start=time(8, 0),
            shift_end=time(17, 0),
            assigned_area='Partial',
            geofence_center_lat=13.93,
            created_by=self.admin,
        )
        self.assertFalse(sched.has_valid_geofence_snapshot())

    def test_complete_snapshot_valid(self):
        sched = EnforcerSchedule.objects.create(
            enforcer=self.enforcer,
            date=date(2026, 5, 3),
            shift_start=time(8, 0),
            shift_end=time(17, 0),
            assigned_area='Snapshot Row',
            geofence_center_lat=13.9373,
            geofence_center_lng=121.6144,
            geofence_radius_meters=100,
            geofence_area_name='Snapshot Row',
            created_by=self.admin,
        )
        self.assertTrue(sched.has_valid_geofence_snapshot())

    def test_bulk_schedule_requires_operational_area_and_populates_snapshot(self):
        self.client.force_authenticate(self.admin)
        url = reverse('schedule_bulk_assign')
        area = OperationalArea.objects.create(
            name='Free Text Area',
            latitude=13.93,
            longitude=121.61,
            radius_meters=100,
            created_by=self.admin,
            updated_by=self.admin,
        )
        res = self.client.post(
            url,
            {
                'enforcer_ids': [self.enforcer.id],
                'dates': ['2027-07-01'],
                'shift_start': '08:00:00',
                'shift_end': '17:00:00',
                'break_start': '12:00:00',
                'break_end': '13:00:00',
                'operational_area_id': area.id,
            },
            format='json',
        )
        self.assertEqual(res.status_code, 201, res.content)
        sched = EnforcerSchedule.objects.get(enforcer=self.enforcer, date=date(2027, 7, 1))
        self.assertEqual(sched.operational_area_id, area.id)
        self.assertTrue(sched.has_valid_geofence_snapshot())


class OperationalAreaDuplicateInactiveTests(APITestCase):

    def setUp(self):
        self.admin = CustomUser.objects.create_user(
            email='admin.dup@example.com',
            password='TestPass123!',
            full_name='Admin Dup',
            id_number='2026-ADM-7706',
            role=CustomUser.Role.ADMIN,
        )
        self.client.force_authenticate(self.admin)

    def test_inactive_duplicate_name_allowed(self):
        p1 = self.client.post(
            LIST_URL,
            {'name': 'Shared Name', 'latitude': 13.93, 'longitude': 121.61},
            format='json',
        ).json()['id']
        self.client.post(deactivate_url(p1))
        res = self.client.post(
            LIST_URL,
            {'name': 'shared name', 'latitude': 13.94, 'longitude': 121.62},
            format='json',
        )
        self.assertEqual(res.status_code, 201, res.content)