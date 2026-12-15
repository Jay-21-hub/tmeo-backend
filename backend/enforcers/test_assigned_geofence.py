"""
TASK-GEO-05 — assigned-area geofence evaluation engine.

Run:  python manage.py test enforcers.test_assigned_geofence --settings=core.test_settings
"""
import math
from datetime import datetime, time, timedelta
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import CustomUser
from enforcers.assigned_geofence import (
    OUTSIDE_CONFIRMED,
    OUTSIDE_PENDING_VERIFICATION,
    INSIDE,
    INACTIVE,
    SUSPENDED,
    NOT_CONFIGURED,
    NOT_APPLICABLE,
    UNCERTAIN,
    LOCATION_UNAVAILABLE,
    classify_distance_reading,
    evaluate_reading_for_schedule,
    parse_accuracy,
    validate_coordinates,
)
from enforcers.duty import AFTER_SHIFT, NO_SCHEDULE, ON_DUTY
from enforcers.models import (
    AssignedAreaGeofenceState,
    EnforcerLocation,
    EnforcerSchedule,
    OperationalArea,
)
from enforcers.notifications import calculate_distance_meters

CENTER = (13.9373, 121.6144)
RADIUS = 100


def mk(role, n=1):
    return CustomUser.objects.create_user(
        email=f'agf-{role}{n}@tmeo.test', password='TmeoTest!2026',
        full_name=f'AGF {role} {n}', id_number=f'2027-{role[:3].upper()}-{n:04d}', role=role,
    )


def schedule_with_snapshot(enforcer, day, admin, center=CENTER, radius=RADIUS, name='Post A',
                           shift=(time(0, 0), time(23, 59)), break_window=None, area_active=False):
    op = None
    if area_active:
        op = OperationalArea.objects.create(
            name=f'Inactive Master {enforcer.id}', latitude=center[0], longitude=center[1],
            radius_meters=radius, is_active=False, created_by=admin, updated_by=admin,
        )
    kw = dict(
        enforcer=enforcer, date=day,
        shift_start=shift[0], shift_end=shift[1],
        assigned_area=name,
        geofence_center_lat=center[0], geofence_center_lng=center[1],
        geofence_radius_meters=radius, geofence_area_name=name,
        created_by=admin,
    )
    if break_window:
        kw['break_start'], kw['break_end'] = break_window
    if op:
        kw['operational_area'] = op
    return EnforcerSchedule.objects.create(**kw)


class ClassifyDistanceTests(APITestCase):
    def test_inside_and_outside_formulas(self):
        d, r, a = 80.0, 100, 10.0
        cls, rel = classify_distance_reading(d, r, a, 75)
        self.assertEqual(cls, 'INSIDE')
        self.assertTrue(rel)
        cls2, _ = classify_distance_reading(200.0, r, a, 75)
        self.assertEqual(cls2, 'OUTSIDE_CANDIDATE')
        cls3, _ = classify_distance_reading(105.0, r, a, 75)
        self.assertEqual(cls3, 'UNCERTAIN')

    def test_missing_accuracy_not_outside_candidate(self):
        cls, rel = classify_distance_reading(500.0, 100, None, 75)
        self.assertEqual(cls, 'UNAVAILABLE')
        self.assertFalse(rel)

    def test_accuracy_exceeds_threshold(self):
        cls, rel = classify_distance_reading(10.0, 100, 76.0, 75)
        self.assertEqual(cls, 'UNAVAILABLE')
        self.assertFalse(rel)

    def test_exact_boundary_inside_side(self):
        r, a = 100, 0.0
        cls, _ = classify_distance_reading(100.0, r, a, 75)
        self.assertEqual(cls, 'INSIDE')

    def test_boundary_uncertain_when_accuracy_overlap(self):
        cls, _ = classify_distance_reading(100.0, 100, 10.0, 75)
        self.assertEqual(cls, 'UNCERTAIN')


class GpsValidationTests(APITestCase):
    def test_invalid_coordinates(self):
        self.assertFalse(validate_coordinates(math.nan, 0))
        self.assertFalse(validate_coordinates(91, 0))
        self.assertFalse(validate_coordinates(0, 181))

    def test_accuracy_parsing(self):
        self.assertIsNone(parse_accuracy(-1))
        self.assertIsNone(parse_accuracy('bad'))
        self.assertEqual(parse_accuracy(12.5), 12.5)


class AssignedGeofenceEngineTests(APITestCase):
    def setUp(self):
        self.admin = mk('admin')
        self.enf = mk('enforcer')
        self.day = timezone.localdate() + timedelta(days=5)
        self.fixed_now = timezone.make_aware(datetime.combine(self.day, time(10, 0)))
        self.sched = schedule_with_snapshot(self.enf, self.day, self.admin)

    def _eval(self, lat, lng, acc=5.0, captured=None, fix_id=None, duty=ON_DUTY, persist=True, sched=None):
        cap = captured or timezone.now()
        return evaluate_reading_for_schedule(
            sched or self.sched, duty, lat, lng, acc, cap,
            client_fix_id=fix_id, persist=persist, enforcer=self.enf,
        )

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_inside_at_center(self, mock_now):
        mock_now.return_value = self.fixed_now
        res = self._eval(CENTER[0], CENTER[1])
        self.assertEqual(res.compliance, INSIDE)

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_outside_requires_three_distinct_readings(self, mock_now):
        mock_now.return_value = self.fixed_now
        far_lat = CENTER[0] + 0.01
        t0 = self.fixed_now
        for i in range(2):
            cap = t0 + timedelta(seconds=20 * (i + 1))
            mock_now.return_value = cap
            res = self._eval(far_lat, CENTER[1], captured=cap, fix_id=f'f{i}')
            self.assertEqual(res.compliance, OUTSIDE_PENDING_VERIFICATION)
            self.assertEqual(res.outside_verification_count, i + 1)
        cap3 = t0 + timedelta(seconds=60)
        mock_now.return_value = cap3
        res3 = self._eval(far_lat, CENTER[1], captured=cap3, fix_id='f2')
        self.assertEqual(res3.compliance, OUTSIDE_CONFIRMED)
        self.assertEqual(res3.outside_verification_count, 3)

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_second_outside_increments_count(self, mock_now):
        mock_now.return_value = self.fixed_now
        far_lat = CENTER[0] + 0.01
        self._eval(far_lat, CENTER[1], fix_id='s0')
        mock_now.return_value = self.fixed_now + timedelta(seconds=30)
        res = self._eval(far_lat, CENTER[1], captured=self.fixed_now + timedelta(seconds=30), fix_id='s1')
        self.assertEqual(res.outside_verification_count, 2)

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_duplicate_fix_does_not_increment(self, mock_now):
        mock_now.return_value = self.fixed_now
        far_lat = CENTER[0] + 0.01
        cap = self.fixed_now
        self._eval(far_lat, CENTER[1], captured=cap, fix_id='dup')
        res2 = self._eval(far_lat, CENTER[1], captured=cap, fix_id='dup')
        self.assertEqual(res2.outside_verification_count, 1)

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_out_of_order_ignored(self, mock_now):
        mock_now.return_value = self.fixed_now
        far_lat = CENTER[0] + 0.01
        later = self.fixed_now + timedelta(seconds=40)
        mock_now.return_value = later
        self._eval(far_lat, CENTER[1], captured=later, fix_id='new')
        mock_now.return_value = self.fixed_now + timedelta(seconds=50)
        earlier = self.fixed_now + timedelta(seconds=10)
        res = self._eval(far_lat, CENTER[1], captured=earlier, fix_id='old')
        self.assertEqual(res.outside_verification_count, 1)

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_inside_resets_streak(self, mock_now):
        mock_now.return_value = self.fixed_now
        far_lat = CENTER[0] + 0.01
        self._eval(far_lat, CENTER[1], fix_id='a')
        mock_now.return_value += timedelta(seconds=1)
        res = self._eval(CENTER[0], CENTER[1], fix_id='b')
        self.assertEqual(res.compliance, INSIDE)
        self.assertEqual(res.outside_verification_count, 0)

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_uncertain_resets_streak(self, mock_now):
        mock_now.return_value = self.fixed_now
        far_lat = CENTER[0] + 0.01
        self._eval(far_lat, CENTER[1], fix_id='o1')
        mock_now.return_value += timedelta(seconds=1)
        # accuracy 10 -> d=105 uncertain at r=100
        uncertain_lat = CENTER[0] + 0.00095
        res = self._eval(uncertain_lat, CENTER[1], acc=10, fix_id='u1')
        self.assertEqual(res.compliance, UNCERTAIN)
        self.assertEqual(res.outside_verification_count, 0)

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_unreliable_accuracy_resets_streak(self, mock_now):
        mock_now.return_value = self.fixed_now
        far_lat = CENTER[0] + 0.01
        self._eval(far_lat, CENTER[1], fix_id='o1')
        mock_now.return_value += timedelta(seconds=1)
        res = self._eval(far_lat, CENTER[1], acc=80, fix_id='badacc')
        self.assertEqual(res.compliance, LOCATION_UNAVAILABLE)
        st = AssignedAreaGeofenceState.objects.get(enforcer=self.enf, schedule=self.sched)
        self.assertEqual(st.outside_verification_count, 0)

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_excessive_gap_invalidates_streak(self, mock_now):
        mock_now.return_value = self.fixed_now
        far_lat = CENTER[0] + 0.01
        self._eval(far_lat, CENTER[1], fix_id='g1')
        gap_cap = self.fixed_now + timedelta(seconds=400)
        mock_now.return_value = gap_cap
        res = self._eval(far_lat, CENTER[1], captured=gap_cap, fix_id='g2')
        self.assertEqual(res.outside_verification_count, 1)

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_stale_location_unavailable(self, mock_now):
        cap = self.fixed_now - timedelta(seconds=200)
        mock_now.return_value = self.fixed_now
        res = self._eval(CENTER[0], CENTER[1], captured=cap)
        self.assertEqual(res.compliance, LOCATION_UNAVAILABLE)
        self.assertFalse(res.gps_fresh)

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_invalid_lat_unavailable(self, mock_now):
        mock_now.return_value = self.fixed_now
        res = self._eval(float('nan'), CENTER[1])
        self.assertEqual(res.compliance, LOCATION_UNAVAILABLE)

    def test_before_shift_inactive(self):
        enf = mk('enforcer', 2)
        day = self.day + timedelta(days=1)
        sched = schedule_with_snapshot(enf, day, self.admin, shift=(time(12, 0), time(17, 0)))
        res = evaluate_reading_for_schedule(
            sched, 'before_shift', CENTER[0], CENTER[1], 5, self.fixed_now, persist=False,
        )
        self.assertEqual(res.compliance, INACTIVE)

    def test_after_shift_inactive(self):
        res = evaluate_reading_for_schedule(
            self.sched, AFTER_SHIFT, CENTER[0], CENTER[1], 5, self.fixed_now, persist=False,
        )
        self.assertEqual(res.compliance, INACTIVE)

    def test_no_schedule_not_applicable(self):
        res = evaluate_reading_for_schedule(
            self.sched, NO_SCHEDULE, CENTER[0], CENTER[1], 5, self.fixed_now, persist=False,
        )
        self.assertEqual(res.compliance, NOT_APPLICABLE)

    def test_on_break_suspended(self):
        enf = mk('enforcer', 3)
        sched = schedule_with_snapshot(
            enf, self.day + timedelta(days=2), self.admin, break_window=(time(10, 0), time(11, 0)),
        )
        res = evaluate_reading_for_schedule(
            sched, 'on_break', CENTER[0], CENTER[1], 5, self.fixed_now, persist=False,
        )
        self.assertEqual(res.compliance, SUSPENDED)

    def test_legacy_schedule_not_configured(self):
        enf = mk('enforcer', 4)
        sched = EnforcerSchedule.objects.create(
            enforcer=enf, date=self.day + timedelta(days=3),
            shift_start=time(8, 0), shift_end=time(17, 0),
            assigned_area='Legacy text only', created_by=self.admin,
        )
        res = evaluate_reading_for_schedule(
            sched, ON_DUTY, CENTER[0], CENTER[1], 5, self.fixed_now, persist=False,
        )
        self.assertEqual(res.compliance, NOT_CONFIGURED)

    @mock.patch('django.utils.timezone.now')
    def test_inactive_master_area_valid_snapshot(self, mock_now):
        mock_now.return_value = self.fixed_now + timedelta(days=4)
        enf = mk('enforcer', 5)
        sched = schedule_with_snapshot(enf, self.day + timedelta(days=4), self.admin, area_active=True)
        self.assertTrue(sched.has_valid_geofence_snapshot())
        res = evaluate_reading_for_schedule(
            sched, ON_DUTY, CENTER[0], CENTER[1], 5, mock_now.return_value, persist=False,
        )
        self.assertEqual(res.compliance, INSIDE)

    @mock.patch('enforcers.assigned_geofence.timezone.now')
    def test_boundary_reassignment_resets_state(self, mock_now):
        mock_now.return_value = self.fixed_now
        far_lat = CENTER[0] + 0.01
        self._eval(far_lat, CENTER[1], fix_id='b1')
        new_center = (CENTER[0] + 0.02, CENTER[1])
        self.sched.geofence_center_lat = new_center[0]
        self.sched.save(update_fields=['geofence_center_lat'])
        mock_now.return_value += timedelta(seconds=30)
        res = self._eval(far_lat, CENTER[1], fix_id='b2', captured=self.fixed_now + timedelta(seconds=30))
        self.assertEqual(res.outside_verification_count, 1)


class VerificationCapTests(APITestCase):
    """Parallel row-lock behavior is not asserted on SQLite (see implementation report)."""

    def setUp(self):
        self.admin = mk('admin', 99)
        self.enf = mk('enforcer', 99)
        self.day = timezone.localdate() + timedelta(days=20)
        self.sched = schedule_with_snapshot(self.enf, self.day, self.admin)

    def test_streak_never_exceeds_configured_required(self):
        far_lat = CENTER[0] + 0.01
        t0 = timezone.make_aware(datetime.combine(self.day, time(10, 0)))
        with mock.patch('enforcers.assigned_geofence.timezone.now') as mock_now:
            for i in range(5):
                cap = t0 + timedelta(seconds=30 * (i + 1))
                mock_now.return_value = cap
                evaluate_reading_for_schedule(
                    self.sched, ON_DUTY, far_lat, CENTER[1], 5.0, cap,
                    client_fix_id=f'cap{i}', persist=True, enforcer=self.enf,
                )
        st = AssignedAreaGeofenceState.objects.get(enforcer=self.enf, schedule=self.sched)
        self.assertEqual(st.outside_verification_count, 3)
        self.assertEqual(st.compliance, OUTSIDE_CONFIRMED)


class UpdateLocationIntegrationTests(APITestCase):
    def setUp(self):
        clock = mock.patch('django.utils.timezone.now', return_value=timezone.make_aware(
            datetime(2026, 12, 14, 10),
        ))
        clock.start()
        self.addCleanup(clock.stop)
        self.enf = mk('enforcer', 9)
        self.admin = mk('admin', 9)
        self.client.force_authenticate(self.enf)
        self.url = reverse('update_location')
        self.day = timezone.localdate()
        schedule_with_snapshot(self.enf, self.day, self.admin)

    def test_response_includes_assigned_fields(self):
        res = self.client.post(
            self.url,
            {'latitude': CENTER[0], 'longitude': CENTER[1], 'accuracy': 8,
             'captured_at': timezone.now().isoformat()},
            format='json',
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn('assigned_area_compliance', res.data)
        self.assertEqual(res.data['assigned_area_compliance'], INSIDE)
        self.assertIn('outside_geofence', res.data)

    @override_settings(GEOFENCE_ASSIGNED_AREA_ENABLED=False)
    def test_feature_flag_disabled(self):
        res = self.client.post(
            self.url, {'latitude': CENTER[0], 'longitude': CENTER[1]}, format='json',
        )
        self.assertEqual(res.data['assigned_area_compliance'], NOT_APPLICABLE)

    def test_sign_off_preserves_city_fields(self):
        res = self.client.post(
            self.url, {'sign_off': True, 'latitude': 0, 'longitude': 0}, format='json',
        )
        self.assertTrue(res.data['signed_off'])
        self.assertIsNone(res.data['outside_geofence'])
        self.assertEqual(res.data['assigned_area_compliance'], NOT_APPLICABLE)

    def test_unauthorized_enforcer_cannot_update_other_location(self):
        other = mk('enforcer', 10)
        schedule_with_snapshot(other, self.day, self.admin)
        url = self.url
        self.client.force_authenticate(other)
        res = self.client.post(
            url, {'latitude': CENTER[0], 'longitude': CENTER[1], 'accuracy': 5, 'captured_at': timezone.now().isoformat()}, format='json',
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(EnforcerLocation.objects.filter(enforcer=self.enf, latitude=CENTER[0]).exists())


class LiveMapExposureTests(APITestCase):
    def setUp(self):
        clock = mock.patch('django.utils.timezone.now', return_value=timezone.make_aware(
            datetime(2026, 12, 14, 10),
        ))
        clock.start()
        self.addCleanup(clock.stop)
        self.admin = mk('admin', 11)
        self.enf = mk('enforcer', 11)
        schedule_with_snapshot(self.enf, timezone.localdate(), self.admin)

    def test_live_locations_do_not_expose_assigned_compliance(self):
        self.client.force_authenticate(self.enf)
        self.client.post(reverse('update_location'), {
            'latitude': CENTER[0], 'longitude': CENTER[1], 'accuracy': 5, 'captured_at': timezone.now().isoformat(),
        }, format='json')
        self.client.force_authenticate(self.admin)
        res = self.client.get(reverse('live_locations'))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data), 1)
        for row in res.data:
            self.assertNotIn('assigned_area_compliance', row)

@override_settings(GEOFENCE_ASSIGNED_AREA_ENABLED=True)
class MeasurementReliabilityTests(APITestCase):
    def setUp(self):
        self.start = timezone.make_aware(datetime(2026, 12, 14, 10))
        clock = mock.patch('django.utils.timezone.now', return_value=self.start)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        alert = mock.patch('enforcers.views.send_geofence_alert')
        self.alert = alert.start()
        self.addCleanup(alert.stop)
        self.enf, self.admin = mk('enforcer'), mk('admin')
        self.schedule = schedule_with_snapshot(self.enf, self.start.date(), self.admin)
        self.client.force_authenticate(self.enf)

    def at(self, seconds):
        return self.start + timedelta(seconds=seconds)

    def post(self, seconds, **changes):
        self.clock.return_value = self.at(seconds)
        payload = {
            'latitude': CENTER[0] + 0.01, 'longitude': CENTER[1],
            'accuracy': 5, 'captured_at': self.at(seconds).isoformat(),
            **changes,
        }
        response = self.client.post(reverse('update_location'), payload, format='json')
        self.assertEqual(response.status_code, 200)
        return response.data

    def state(self):
        return AssignedAreaGeofenceState.objects.get(schedule=self.schedule)

    def live(self, seconds):
        self.clock.return_value = self.at(seconds)
        self.client.force_authenticate(self.admin)
        try:
            return self.client.get(reverse('live_locations')).data
        finally:
            self.client.force_authenticate(self.enf)

    def status_at(self, seconds):
        self.clock.return_value = self.at(seconds)
        return self.client.get(reverse('today_status')).data['assigned_area_compliance']

    def test_initial_outside_assignment_inside_city_without_prior_entry(self):
        # The schedule is a 100 m circle at the legacy 5 km city center.
        # Start outside the assignment, but inside the city circle. No entry
        # into the assigned area is required to establish noncompliance.
        self.assertFalse(AssignedAreaGeofenceState.objects.exists())
        self.assertGreater(calculate_distance_meters(
            CENTER[0] + 0.01, CENTER[1], *CENTER), RADIUS + 5)
        self.assertLess(calculate_distance_meters(
            CENTER[0] + 0.01, CENTER[1], *CENTER), 5000 - 5)
        for index, seconds in enumerate((0, 15, 30), 1):
            result = self.post(seconds)
            self.assertTrue(result['measurement_accepted'])
            self.assertIs(result['outside_geofence'], False)
            self.assertEqual(result['outside_verification_count'], index)
            self.assertEqual(result['assigned_area_compliance'],
                             OUTSIDE_CONFIRMED if index == 3 else OUTSIDE_PENDING_VERIFICATION)
        self.assertEqual(self.status_at(31), OUTSIDE_CONFIRMED)
        self.alert.assert_not_called()  # This is the legacy CITY alert, not GEO-06.
        inside = self.post(45, latitude=CENTER[0])
        self.assertEqual(inside['assigned_area_compliance'], INSIDE)
        self.assertEqual(inside['outside_verification_count'], 0)
        self.assertEqual(self.post(60)['assigned_area_compliance'], OUTSIDE_PENDING_VERIFICATION)

    def test_retransmissions_and_equal_instants_do_not_move_either_clock(self):
        self.post(0)
        self.post(10)
        before = self.state().updated_at
        for timestamp in [self.at(0).isoformat(), self.at(10).isoformat(), self.at(10).timestamp()]:
            result = self.post(20, captured_at=timestamp, latitude=CENTER[0] + 1)
            self.assertFalse(result['measurement_accepted'])
            self.assertEqual(result['outside_verification_count'], 2)
        self.assertEqual(self.state().updated_at, before)
        self.assertEqual(EnforcerLocation.objects.get().captured_at, self.at(10))
        self.alert.assert_not_called()
        self.assertEqual(self.post(30)['assigned_area_compliance'], OUTSIDE_CONFIRMED)

    def test_inside_then_older_outside(self):
        self.post(0)
        self.post(20, latitude=CENTER[0])
        self.post(30, captured_at=self.at(10).isoformat())
        self.assertEqual(self.state().compliance, INSIDE)
        self.assertEqual(self.state().last_fix_captured_at, self.at(20))
        self.assertEqual(self.state().outside_verification_count, 0)

    def test_stale_and_poor_older_fixes_do_not_reset_or_alert(self):
        self.post(0)
        self.post(1)
        for offset, accuracy in [(-200, 5), (-125, 5), (-1, 90)]:
            result = self.post(2, captured_at=self.at(offset).isoformat(),
                               accuracy=accuracy, latitude=CENTER[0] + 1)
            self.assertFalse(result['measurement_accepted'])
            self.assertIsNone(result['outside_geofence'])
            self.assertEqual(self.state().outside_verification_count, 2)
        self.alert.assert_not_called()

    def test_invalid_capture_cannot_seed_or_poison_chronology(self):
        for timestamp in [None, '', 'bad', '2026-12-14T10:00:00', '2026-02-30T10:00:00Z',
                          '2026-12-14T10:00:00+08:99', True, self.at(1).isoformat(), 10**50]:
            with self.subTest(timestamp=timestamp):
                result = self.post(0, captured_at=timestamp, latitude=CENTER[0] + 1)
                self.assertEqual(result['assigned_area_compliance'], LOCATION_UNAVAILABLE)
                self.assertFalse(result['measurement_accepted'])
        self.assertFalse(EnforcerLocation.objects.exists())
        self.assertFalse(AssignedAreaGeofenceState.objects.exists())
        self.alert.assert_not_called()
        self.assertEqual(self.post(0)['outside_verification_count'], 1)

    def test_omitted_timestamp_or_accuracy(self):
        for extra in [{'accuracy': 5}, {'captured_at': self.start.isoformat()}]:
            response = self.client.post(reverse('update_location'), {
                'latitude': CENTER[0] + 1, 'longitude': CENTER[1], **extra,
            }, format='json')
            self.assertEqual(response.data['assigned_area_compliance'], LOCATION_UNAVAILABLE)
            self.assertFalse(response.data['measurement_accepted'])
        self.assertFalse(EnforcerLocation.objects.exists())
        self.alert.assert_not_called()

    def test_invalid_coordinates_are_controlled_errors(self):
        for coordinate in ['NaN', 'inf', '-Infinity', True, 10**400]:
            response = self.client.post(reverse('update_location'), {
                'latitude': coordinate, 'longitude': CENTER[1], 'accuracy': 5,
                'captured_at': self.start.isoformat(),
            }, format='json')
            self.assertEqual(response.status_code, 400)
        self.assertFalse(EnforcerLocation.objects.exists())

    def test_poor_fixes_reset_streak_without_refreshing_location(self):
        self.post(0)
        for t, accuracy in enumerate([None, -1, 76, 'NaN', 'inf', True], 1):
            result = self.post(t, latitude=CENTER[0] + 1, accuracy=accuracy)
            self.assertFalse(result['measurement_accepted'])
            self.assertEqual(result['assigned_area_compliance'], LOCATION_UNAVAILABLE)
            self.assertEqual(self.state().outside_verification_count, 0)
        self.assertFalse(self.post(10, captured_at=self.at(4).isoformat())['measurement_accepted'])
        loc = EnforcerLocation.objects.get()
        self.assertEqual(loc.updated_at, self.start)
        self.assertEqual(loc.captured_at, self.start)
        self.assertEqual(loc.latitude, CENTER[0] + 0.01)
        self.alert.assert_not_called()

    def test_capture_age_governs_map_and_effective_compliance(self):
        self.post(100, captured_at=self.start.isoformat())
        self.assertEqual(self.live(120)[0]['age_seconds'], 120)
        self.assertEqual(self.status_at(120), OUTSIDE_PENDING_VERIFICATION)
        self.assertEqual(self.live(121), [])
        self.assertEqual(self.status_at(121), LOCATION_UNAVAILABLE)
        self.assertEqual(self.status_at(181), LOCATION_UNAVAILABLE)

    def test_confirmed_expires_without_post_and_late_retry_cannot_revive(self):
        for t in (0, 1, 2):
            self.post(t)
        self.assertEqual(self.status_at(3), OUTSIDE_CONFIRMED)
        self.assertEqual(self.status_at(123), LOCATION_UNAVAILABLE)
        retry = self.post(124, captured_at=self.at(2).isoformat())
        self.assertEqual(retry['assigned_area_compliance'], LOCATION_UNAVAILABLE)
        self.assertEqual(self.post(183)['outside_verification_count'], 1)

    def test_sign_off_blocks_inflight_fix_and_restarts_streak(self):
        self.post(0)
        self.post(1)
        self.post(4, latitude=0, longitude=0, sign_off=True)
        self.assertEqual(self.state().last_fix_captured_at, self.at(1))
        self.assertEqual(self.state().outside_verification_count, 0)
        self.assertFalse(self.post(5, captured_at=self.at(3).isoformat())['measurement_accepted'])
        self.assertEqual(self.live(5), [])
        self.assertEqual(self.post(6)['outside_verification_count'], 1)

    def test_silent_short_break_interrupts_progress(self):
        self.schedule.break_start = time(10, 0, 5)
        self.schedule.break_end = time(10, 0, 15)
        self.schedule.save()
        self.post(0)
        self.post(1)
        self.assertEqual(self.status_at(10), SUSPENDED)
        self.assertEqual(self.status_at(16), LOCATION_UNAVAILABLE)
        delayed = self.post(17, captured_at=self.at(10).isoformat(), latitude=CENTER[0] + 1)
        self.assertFalse(delayed['measurement_accepted'])
        self.alert.assert_not_called()
        self.assertEqual(self.post(18)['outside_verification_count'], 1)

    def test_break_post_resets_progress(self):
        self.schedule.break_start = time(10, 0, 5)
        self.schedule.break_end = time(10, 0, 15)
        self.schedule.save()
        self.post(0)
        self.assertEqual(self.post(10)['assigned_area_compliance'], SUSPENDED)
        self.assertEqual(self.state().outside_verification_count, 0)
        self.assertEqual(self.post(20)['outside_verification_count'], 1)

    def test_reassignment_invalidates_current_result_before_next_fix(self):
        self.post(0)
        self.post(1)
        self.schedule.geofence_center_lat += 0.02
        self.schedule.save()
        self.assertEqual(self.status_at(2), LOCATION_UNAVAILABLE)
        self.assertEqual(self.post(3)['outside_verification_count'], 1)

    @override_settings(GEOFENCE_ASSIGNED_AREA_ENABLED=False)
    def test_disabled_still_protects_city_and_live_location(self):
        result = self.post(0, captured_at=self.at(-121).isoformat(), latitude=CENTER[0] + 1)
        self.assertEqual(result['assigned_area_compliance'], NOT_APPLICABLE)
        self.assertFalse(result['measurement_accepted'])
        self.assertFalse(EnforcerLocation.objects.exists())
        self.alert.assert_not_called()
        self.assertTrue(self.post(1)['measurement_accepted'])
        self.assertFalse(AssignedAreaGeofenceState.objects.exists())

    def test_uncertain_city_boundary_does_not_trigger_alert(self):
        result = self.post(0, latitude=CENTER[0] + 0.045, accuracy=50)
        self.assertIsNone(result['outside_geofence'])
        self.alert.assert_not_called()

    def test_uncertain_reset_preserves_chronology_without_location_row(self):
        # Exercise the evaluator independently of the live marker's own guard.
        def evaluate(at, delta):
            return evaluate_reading_for_schedule(
                self.schedule, ON_DUTY, CENTER[0] + delta, CENTER[1], 10, self.at(at),
            )

        self.clock.return_value = self.at(20)
        evaluate(0, 0.01)
        self.assertEqual(evaluate(15, 0.00095).compliance, UNCERTAIN)
        for offset, delta in [(10, 0.01), (15, 0.02), (0, 0.01)]:
            self.assertEqual(evaluate(offset, delta).compliance, UNCERTAIN)
        self.assertEqual(self.state().last_fix_captured_at, self.at(15))
        self.assertEqual(self.state().outside_verification_count, 0)

    def test_rejected_timestamp_after_progress_does_not_advance_or_clear_it(self):
        self.post(0)
        self.post(1)
        for timestamp in [None, 'bad', self.at(999).isoformat()]:
            result = self.post(2, captured_at=timestamp)
            self.assertFalse(result['measurement_accepted'])
            self.assertEqual(self.state().outside_verification_count, 2)
            self.assertEqual(self.state().last_fix_captured_at, self.at(1))
        self.assertEqual(self.post(3)['assigned_area_compliance'], OUTSIDE_CONFIRMED)

    def test_old_location_without_capture_time_is_not_live(self):
        EnforcerLocation.objects.create(enforcer=self.enf, latitude=CENTER[0], longitude=CENTER[1])
        self.assertEqual(self.live(1), [])
        self.assertTrue(self.post(2)['measurement_accepted'])
        self.assertEqual(len(self.live(3)), 1)

    def test_pre_upgrade_future_state_does_not_block_recovery(self):
        self.post(0)
        AssignedAreaGeofenceState.objects.filter(schedule=self.schedule).update(
            last_fix_captured_at=self.at(3600), compliance=OUTSIDE_CONFIRMED, outside_verification_count=3,
        )
        self.assertEqual(self.status_at(1), LOCATION_UNAVAILABLE)
        self.assertEqual(self.post(2)['outside_verification_count'], 1)


# PostgreSQL-only regression for actual overlapping requests on separate connections.
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.db import connection, connections
from django.test import TransactionTestCase
from rest_framework.test import APIClient


@override_settings(GEOFENCE_ASSIGNED_AREA_ENABLED=True,
                   GEOFENCE_OUTSIDE_STREAK_REQUIRED=3)
class PostgreSQLGeofenceConcurrencyTests(TransactionTestCase):
    def setUp(self):
        if connection.vendor != 'postgresql':
            self.skipTest('Requires PostgreSQL row locks')
        self.admin, self.enf = mk('admin', 91), mk('enforcer', 91)

    def race(self, user_id, url, bodies):
        barrier = Barrier(2)

        def worker(body):
            try:
                client = APIClient()
                client.force_authenticate(CustomUser.objects.get(pk=user_id))
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute("SET statement_timeout = '20s'")
                barrier.wait(timeout=10)
                response = client.post(url, body, format='json')
                return response.status_code, response.json()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(worker, bodies))

    def test_concurrent_duplicate_first_fix_counts_once(self):
        now = timezone.make_aware(datetime(2026, 12, 14, 10))
        schedule = schedule_with_snapshot(self.enf, now.date(), self.admin)
        body = {'latitude': CENTER[0] + 0.01, 'longitude': CENTER[1],
                'accuracy': 5, 'captured_at': now.isoformat()}
        with mock.patch('django.utils.timezone.now', return_value=now), \
             mock.patch('enforcers.views.send_geofence_alert') as city_alert:
            results = self.race(self.enf.pk, reverse('update_location'), [body, body])
            city_alert.assert_not_called()
        self.assertEqual([code for code, _ in results], [200, 200])
        self.assertEqual(sum(bool(data['measurement_accepted']) for _, data in results), 1)
        state = AssignedAreaGeofenceState.objects.get(schedule=schedule)
        self.assertEqual(state.outside_verification_count, 1)
        self.assertEqual(state.compliance, OUTSIDE_PENDING_VERIFICATION)
        self.assertEqual(EnforcerLocation.objects.filter(enforcer=self.enf).count(), 1)

    def test_concurrent_schedule_creation_cannot_silently_overwrite(self):
        areas = [OperationalArea.objects.create(
            name=f'Concurrency Post {i}', latitude=CENTER[0], longitude=CENTER[1],
            radius_meters=100 + i, created_by=self.admin, updated_by=self.admin,
            is_active=True) for i in (1, 2)]
        day = timezone.localdate() + timedelta(days=3)
        bodies = [{'enforcer_ids': [self.enf.pk], 'dates': [day.isoformat()],
                   'shift_start': '08:00', 'shift_end': '17:00',
                   'operational_area_id': area.pk, 'overwrite': False}
                  for area in areas]
        results = self.race(self.admin.pk, '/api/enforcers/schedules/bulk-assign/', bodies)
        self.assertEqual(sorted(code for code, _ in results), [201, 409])
        winner = next(i for i, (code, _) in enumerate(results) if code == 201)
        saved = EnforcerSchedule.objects.get(enforcer=self.enf, date=day)
        self.assertEqual(saved.operational_area_id, areas[winner].pk)
        self.assertEqual(saved.geofence_radius_meters, areas[winner].radius_meters)
