"""
Schedule-based assigned-area geofence evaluation (TASK-GEO-05).

Uses EnforcerSchedule snapshot fields (not the mutable OperationalArea row).
City-wide Lucena geofence remains in views.py / EnforcerLocation episode fields.
"""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as dt_timezone

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from enforcers.duty import (
    AFTER_SHIFT,
    BEFORE_SHIFT,
    NO_SCHEDULE,
    ON_BREAK,
    ON_DUTY,
    resolve_duty,
)
from accounts.models import CustomUser
from enforcers.models import AssignedAreaGeofenceState, EnforcerSchedule
from enforcers.geofence_incidents import observe, reconcile_open_incidents
from enforcers.notifications import calculate_distance_meters

# Public compliance states (API + persistence).
NOT_APPLICABLE = 'NOT_APPLICABLE'
NOT_CONFIGURED = 'NOT_CONFIGURED'
INACTIVE = 'INACTIVE'
SUSPENDED = 'SUSPENDED'
INSIDE = 'INSIDE'
OUTSIDE_PENDING_VERIFICATION = 'OUTSIDE_PENDING_VERIFICATION'
OUTSIDE_CONFIRMED = 'OUTSIDE_CONFIRMED'
UNCERTAIN = 'UNCERTAIN'
LOCATION_UNAVAILABLE = 'LOCATION_UNAVAILABLE'

READING_INSIDE = 'INSIDE'
READING_OUTSIDE_CANDIDATE = 'OUTSIDE_CANDIDATE'
READING_UNCERTAIN = 'UNCERTAIN'
READING_UNAVAILABLE = 'UNAVAILABLE'


@dataclass
class GpsReading:
    latitude: float
    longitude: float
    accuracy_m: float | None
    captured_at: datetime | None
    fingerprint: str
    fresh: bool
    reliable: bool


@dataclass
class EvaluationResult:
    compliance: str
    assigned_area_name: str | None
    assigned_area_distance_meters: float | None
    assigned_area_radius_meters: int | None
    gps_accuracy_meters: float | None
    gps_reliable: bool
    gps_fresh: bool
    outside_verification_count: int
    outside_verification_required: int
    evaluation_timestamp: str
    reading_class: str | None = None
    processed: bool = False


def policy():
    return {
        'enabled': getattr(settings, 'GEOFENCE_ASSIGNED_AREA_ENABLED', False),
        'max_accuracy_m': getattr(settings, 'GEOFENCE_MAX_ACCURACY_M', 75),
        'streak_required': getattr(settings, 'GEOFENCE_OUTSIDE_STREAK_REQUIRED', 3),
        'freshness': timedelta(seconds=getattr(settings, 'GEOFENCE_LOCATION_FRESHNESS_SECONDS', 120)),
        'unavailable': timedelta(seconds=getattr(settings, 'GEOFENCE_LOCATION_UNAVAILABLE_SECONDS', 180)),
        'max_gap': timedelta(seconds=getattr(settings, 'GEOFENCE_VERIFICATION_MAX_GAP_SECONDS', 180)),
    }


def snapshot_from_schedule(schedule: EnforcerSchedule) -> tuple[float, float, int, str] | None:
    if not schedule.has_valid_geofence_snapshot():
        return None
    return (
        schedule.geofence_center_lat,
        schedule.geofence_center_lng,
        schedule.geofence_radius_meters,
        schedule.geofence_area_name.strip(),
    )


def parse_captured_at(raw, server_now):
    """Accept aware ISO timestamps or UTC Unix seconds/milliseconds. No future skew."""
    try:
        if isinstance(raw, datetime):
            dt = raw
        elif type(raw) in (int, float):
            dt = datetime.fromtimestamp(raw / 1000 if raw > 1e12 else raw, tz=dt_timezone.utc)
        elif isinstance(raw, str) and re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}'
            r'(?:[.][0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9])', raw.strip()
        ):
            dt = datetime.fromisoformat(raw.strip())
        else:
            return None
        if timezone.is_naive(dt):
            return None
        dt = dt.astimezone(dt_timezone.utc)
        return dt if dt <= server_now else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def validate_coordinates(lat, lng) -> bool:
    return (
        type(lat) in (float, int) and type(lng) in (float, int)
        and -90 <= lat <= 90 and -180 <= lng <= 180
    )


def parse_accuracy(raw) -> float | None:
    if isinstance(raw, bool) or raw is None or raw == '':
        return None
    try:
        acc = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(acc) or acc < 0:
        return None
    return acc


def build_fingerprint(lat, lng, captured_at: timezone.datetime, client_fix_id=None) -> str:
    if client_fix_id:
        return hashlib.sha256(str(client_fix_id).encode()).hexdigest()[:64]
    key = f'{captured_at.isoformat()}|{lat:.7f}|{lng:.7f}'
    return hashlib.sha256(key.encode()).hexdigest()[:64]


def classify_distance_reading(distance_m: float, radius_m: int, accuracy_m: float | None, max_accuracy_m: int):
    """
    Accuracy-aware estimate (not proof of physical location):
      INSIDE:            d + a <= r
      OUTSIDE_CANDIDATE: d - a > r  (requires finite accuracy)
      UNCERTAIN:         otherwise
    """
    r = float(radius_m)
    d = float(distance_m)
    accuracy_m = parse_accuracy(accuracy_m)
    if accuracy_m is None or accuracy_m > max_accuracy_m:
        return READING_UNAVAILABLE, False
    a = float(accuracy_m)
    if d + a <= r:
        return READING_INSIDE, True
    if d - a > r:
        return READING_OUTSIDE_CANDIDATE, True
    return READING_UNCERTAIN, True


def eligibility_compliance(duty_state: str, enabled: bool) -> str | None:
    if not enabled:
        return NOT_APPLICABLE
    if duty_state == NO_SCHEDULE:
        return NOT_APPLICABLE
    if duty_state in (BEFORE_SHIFT, AFTER_SHIFT):
        return INACTIVE
    if duty_state == ON_BREAK:
        return SUSPENDED
    return None


def _blank_result(compliance: str, required: int, now) -> EvaluationResult:
    return EvaluationResult(
        compliance=compliance,
        assigned_area_name=None,
        assigned_area_distance_meters=None,
        assigned_area_radius_meters=None,
        gps_accuracy_meters=None,
        gps_reliable=False,
        gps_fresh=False,
        outside_verification_count=0,
        outside_verification_required=required,
        evaluation_timestamp=now.isoformat(),
        reading_class=None,
    )


def _result_from_state(state: AssignedAreaGeofenceState, distance_m, accuracy_m, reliable, fresh, required, now, reading_class):
    return EvaluationResult(
        compliance=state.compliance,
        assigned_area_name=state.boundary_name,
        assigned_area_distance_meters=round(distance_m, 1) if distance_m is not None else None,
        assigned_area_radius_meters=state.boundary_radius_m,
        gps_accuracy_meters=accuracy_m,
        gps_reliable=reliable,
        gps_fresh=fresh,
        outside_verification_count=state.outside_verification_count,
        outside_verification_required=required,
        evaluation_timestamp=now.isoformat(),
        reading_class=reading_class,
    )


def _boundary_matches(state: AssignedAreaGeofenceState, lat, lng, radius_m, name) -> bool:
    return (
        state.boundary_lat == lat
        and state.boundary_lng == lng
        and state.boundary_radius_m == radius_m
        and state.boundary_name == name
    )


def measurement(lat, lng, accuracy_raw, captured_raw, now, client_fix_id=None):
    cfg = policy()
    captured = parse_captured_at(captured_raw, now)
    accuracy = parse_accuracy(accuracy_raw)
    fresh = captured is not None and now - captured <= min(cfg['freshness'], cfg['unavailable'])
    valid = validate_coordinates(lat, lng)
    reliable = fresh and valid and accuracy is not None and accuracy <= cfg['max_accuracy_m']
    fingerprint = build_fingerprint(lat, lng, captured, client_fix_id) if fresh and valid else ''
    return GpsReading(lat, lng, accuracy, captured, fingerprint, fresh, reliable)


def same_duty_period(schedule, captured, now):
    """Check the duty interval even if no location arrived during the break."""
    if captured is None or captured > now or now - captured >= timedelta(days=1):
        return False
    start, end = timezone.localtime(captured), timezone.localtime(now)
    if start.date() != schedule.date or end.date() != schedule.date:
        return False
    if resolve_duty(schedule, start.time())['state'] != ON_DUTY:
        return False
    if resolve_duty(schedule, end.time())['state'] != ON_DUTY:
        return False
    return not (schedule.break_start and schedule.break_end
                and start.time() < schedule.break_start <= end.time())


def reset_progress(schedule, compliance):
    if schedule:
        updates = dict(compliance=compliance, outside_verification_count=0, updated_at=timezone.now())
        if compliance == NOT_CONFIGURED:
            updates['has_verified_entry'] = False
        AssignedAreaGeofenceState.objects.filter(schedule=schedule).update(**updates)


def effective_result(schedule, duty_state, now, state=None):
    """Read-only projection. Persisted decisions expire without another POST."""
    cfg = policy()
    required = cfg['streak_required']
    idle = eligibility_compliance(duty_state, cfg['enabled'])
    if idle or schedule is None:
        return _blank_result(idle or NOT_APPLICABLE, required, now)
    snap = snapshot_from_schedule(schedule)
    if snap is None:
        return _blank_result(NOT_CONFIGURED, required, now)
    state = state or AssignedAreaGeofenceState.objects.filter(schedule=schedule, enforcer_id=schedule.enforcer_id).first()
    if (state and _boundary_matches(state, *snap)
            and state.compliance in (INSIDE, UNCERTAIN, OUTSIDE_PENDING_VERIFICATION, OUTSIDE_CONFIRMED)
            and same_duty_period(schedule, state.last_fix_captured_at, now)
            and now - state.last_fix_captured_at <= min(cfg['freshness'], cfg['unavailable'])
            and (not state.outside_verification_count or
                 now - state.last_fix_captured_at <= cfg['max_gap'])):
        return _result_from_state(state, None, None, True, True, required, now, None)
    result = _blank_result(LOCATION_UNAVAILABLE, required, now)
    result.assigned_area_name, result.assigned_area_radius_meters = snap[3], snap[2]
    return result


def evaluate_reading_for_schedule(
    schedule, duty_state, lat, lng, accuracy_raw, captured_raw, client_fix_id=None,
    *, persist=True, enforcer=None,
):
    if enforcer is not None and enforcer.pk != schedule.enforcer_id:
        raise ValueError('Measurement does not belong to this schedule.')
    now = timezone.now()
    fix = measurement(lat, lng, accuracy_raw, captured_raw, now, client_fix_id)
    return evaluate_fix(schedule, duty_state, fix, now, persist=persist)


@transaction.atomic
def evaluate_fix(schedule, duty_state, fix, now, *, persist=True):
    cfg = policy()
    required = cfg['streak_required']
    idle = eligibility_compliance(duty_state, cfg['enabled'])
    snap = snapshot_from_schedule(schedule) if schedule else None
    if persist and schedule and cfg['enabled']:
        # Shared lock order with update-location and the stale-device sweep.
        user = CustomUser.objects.select_for_update().get(pk=schedule.enforcer_id)
        if not (user.is_enforcer and user.is_active and user.is_currently_active):
            reconcile_open_incidents(user, None, NO_SCHEDULE, now)
            idle = NOT_APPLICABLE
        else:
            reconcile_open_incidents(user, schedule, duty_state, now)
    if idle or not snap:
        compliance = idle or (NOT_CONFIGURED if schedule else NOT_APPLICABLE)
        if persist:
            reset_progress(schedule, compliance)
        return _blank_result(compliance, required, now)

    lat, lng, radius, name = snap
    captured = fix.captured_at
    if (not fix.fresh or not fix.fingerprint
            or not same_duty_period(schedule, captured, now)):
        result = _blank_result(LOCATION_UNAVAILABLE, required, now)
        result.assigned_area_name, result.assigned_area_radius_meters = name, radius
        result.gps_accuracy_meters = fix.accuracy_m
        return result

    distance = calculate_distance_meters(fix.latitude, fix.longitude, lat, lng)
    kind, reliable = classify_distance_reading(distance, radius, fix.accuracy_m, cfg['max_accuracy_m'])
    if not persist:
        state = AssignedAreaGeofenceState(
            boundary_radius_m=radius, boundary_name=name,
            compliance=_compliance_from_reading(kind, 0, required),
        )
        return _result_from_state(state, distance, fix.accuracy_m, reliable, True, required, now, kind)

    with transaction.atomic():
        state = _get_or_create_state_locked(schedule.enforcer, schedule, *snap)
        previous = state.last_fix_captured_at
        # Pre-upgrade state may contain a future timestamp. Never let it block recovery.
        if previous and previous <= now:
            if captured <= previous or state.last_fix_fingerprint == fix.fingerprint:
                return effective_result(schedule, duty_state, now, state)

        if not _boundary_matches(state, *snap):
            state.has_verified_entry = False
        if (not _boundary_matches(state, *snap)
                or not same_duty_period(schedule, previous, now)
                or captured - previous > cfg['max_gap']):
            state.outside_verification_count = 0
            state.boundary_lat, state.boundary_lng, state.boundary_radius_m, state.boundary_name = snap

        # Never clear the chronological guard when the outside streak ends.
        state.last_fix_fingerprint = fix.fingerprint
        state.last_fix_captured_at = captured
        if kind == READING_OUTSIDE_CANDIDATE:
            state.outside_verification_count = min(required, state.outside_verification_count + 1)
        else:
            state.outside_verification_count = 0
        state.compliance = _compliance_from_reading(kind, state.outside_verification_count, required)
        if state.compliance == INSIDE:
            state.has_verified_entry = True
        state.save()
        observe(state, schedule, kind, now, captured)
        result = _result_from_state(state, distance, fix.accuracy_m, reliable, True, required, now, kind)
        result.processed = True
        return result


def _compliance_from_reading(reading_class: str, streak: int, required: int) -> str:
    if reading_class == READING_INSIDE:
        return INSIDE
    if reading_class == READING_UNCERTAIN:
        return UNCERTAIN
    if reading_class == READING_UNAVAILABLE:
        return LOCATION_UNAVAILABLE
    if streak >= required:
        return OUTSIDE_CONFIRMED
    if streak > 0:
        return OUTSIDE_PENDING_VERIFICATION
    return UNCERTAIN


def _get_or_create_state_locked(enforcer, schedule, lat, lng, radius_m, name):
    state, _ = AssignedAreaGeofenceState.objects.select_for_update().get_or_create(
        enforcer=enforcer,
        schedule=schedule,
        defaults={
            'boundary_lat': lat,
            'boundary_lng': lng,
            'boundary_radius_m': radius_m,
            'boundary_name': name,
            'compliance': INSIDE,
        },
    )
    return state


def result_to_response(result: EvaluationResult) -> dict:
    return {
        'assigned_area_compliance': result.compliance,
        'assigned_area_name': result.assigned_area_name,
        'assigned_area_distance_meters': result.assigned_area_distance_meters,
        'assigned_area_radius_meters': result.assigned_area_radius_meters,
        'gps_accuracy_meters': result.gps_accuracy_meters,
        'gps_reliable': result.gps_reliable,
        'gps_fresh': result.gps_fresh,
        'outside_verification_count': result.outside_verification_count,
        'outside_verification_required': result.outside_verification_required,
        'evaluation_timestamp': result.evaluation_timestamp,
    }