"""
Operational area resolution and schedule geofence snapshots (TASK-GEO-04).

Server-authoritative: clients supply operational_area_id only; coordinates,
radius, and assigned_area label are copied from the saved OperationalArea row.
"""
import math

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import (
    OPERATIONAL_AREA_MAX_RADIUS_M,
    OPERATIONAL_AREA_MIN_RADIUS_M,
    OperationalArea,
)

# Write payloads must never set these directly.
PROTECTED_SNAPSHOT_KEYS = frozenset({
    'geofence_center_lat',
    'geofence_center_lng',
    'geofence_radius_meters',
    'geofence_area_name',
})


def validate_operational_area_boundary(area: OperationalArea):
    """Raise DRF ValidationError when the master row cannot form a snapshot."""
    lat, lng = area.latitude, area.longitude
    r = area.radius_meters
    errors = {}
    if lat is None or lng is None or not all(math.isfinite(v) for v in (lat, lng)):
        errors['operational_area_id'] = 'Operational area has invalid coordinates.'
    elif not (-90 <= lat <= 90 and -180 <= lng <= 180):
        errors['operational_area_id'] = 'Operational area coordinates are out of range.'
    if r is None or not (OPERATIONAL_AREA_MIN_RADIUS_M <= r <= OPERATIONAL_AREA_MAX_RADIUS_M):
        errors['operational_area_id'] = (
            f'Operational area radius must be between {OPERATIONAL_AREA_MIN_RADIUS_M} '
            f'and {OPERATIONAL_AREA_MAX_RADIUS_M} meters.'
        )
    if errors:
        raise serializers.ValidationError(errors)


def get_assignable_operational_area(area_id, *, for_update=False):
    """
    Load an operational area suitable for new assignment or explicit reassignment.
    `for_update` locks the row inside the current transaction when supported.
    """
    if area_id is None:
        raise serializers.ValidationError({'operational_area_id': 'Operational area is required.'})
    try:
        pk = int(area_id)
    except (TypeError, ValueError):
        raise serializers.ValidationError({'operational_area_id': 'Invalid operational area id.'})
    qs = OperationalArea.objects.all()
    if for_update:
        qs = qs.select_for_update()
    try:
        area = qs.get(pk=pk)
    except OperationalArea.DoesNotExist:
        raise serializers.ValidationError({'operational_area_id': 'Operational area not found.'})
    if not area.is_active:
        raise serializers.ValidationError({'operational_area_id': 'Operational area is inactive and cannot be assigned.'})
    validate_operational_area_boundary(area)
    return area


def snapshot_fields_from_area(area: OperationalArea) -> dict:
    """Dict of model fields to persist on EnforcerSchedule (includes FK + snapshot)."""
    return {
        'operational_area': area,
        'assigned_area': area.name,
        'geofence_center_lat': area.latitude,
        'geofence_center_lng': area.longitude,
        'geofence_radius_meters': area.radius_meters,
        'geofence_area_name': area.name,
    }


def strip_protected_schedule_keys(data: dict) -> dict:
    """Remove snapshot tampering keys from incoming request data."""
    if not data:
        return data
    cleaned = dict(data)
    for key in PROTECTED_SNAPSHOT_KEYS:
        cleaned.pop(key, None)
    return cleaned