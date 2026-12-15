import math

from rest_framework import serializers

from .models import (
    OPERATIONAL_AREA_DEFAULT_RADIUS_M,
    OPERATIONAL_AREA_MAX_RADIUS_M,
    OPERATIONAL_AREA_MIN_RADIUS_M,
    OperationalArea,
)


def _validate_coordinate(value, low, high, label):
    if value is None:
        raise serializers.ValidationError(f'{label} is required.')
    if not math.isfinite(value) or value < low or value > high:
        raise serializers.ValidationError(
            f'{label} must be between {low} and {high}.'
        )
    return value


def _normalize_name(value):
    return ' '.join((value or '').split())


class OperationalAreaSerializer(serializers.ModelSerializer):
    """Admin-only operational post CRUD (no hard delete — deactivate instead)."""

    class Meta:
        model = OperationalArea
        fields = [
            'id', 'name', 'description', 'latitude', 'longitude',
            'radius_meters', 'is_active', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'is_active', 'created_at', 'updated_at']

    def validate_name(self, value):
        value = _normalize_name(value)
        if not value:
            raise serializers.ValidationError('Area name is required.')
        return value

    def validate_description(self, value):
        return (value or '').strip()

    def validate_latitude(self, value):
        return _validate_coordinate(value, -90, 90, 'Latitude')

    def validate_longitude(self, value):
        return _validate_coordinate(value, -180, 180, 'Longitude')

    def validate_radius_meters(self, value):
        if value is None:
            return OPERATIONAL_AREA_DEFAULT_RADIUS_M
        if not isinstance(value, int) or isinstance(value, bool):
            raise serializers.ValidationError('Radius must be a whole number of meters.')
        if value < OPERATIONAL_AREA_MIN_RADIUS_M or value > OPERATIONAL_AREA_MAX_RADIUS_M:
            raise serializers.ValidationError(
                f'Radius must be between {OPERATIONAL_AREA_MIN_RADIUS_M} and '
                f'{OPERATIONAL_AREA_MAX_RADIUS_M} meters.'
            )
        return value

    def _active_name_clash(self, name):
        qs = OperationalArea.objects.filter(name__iexact=name, is_active=True)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        return qs.exists()

    def validate(self, attrs):
        name = attrs.get('name', _normalize_name(self.instance.name) if self.instance else '')
        will_be_active = attrs.get('is_active', self.instance.is_active if self.instance else True)
        if will_be_active and name and self._active_name_clash(name):
            raise serializers.ValidationError(
                {'name': 'An active operational area with this name already exists.'}
            )
        return attrs


class OperationalAreaWriteSerializer(OperationalAreaSerializer):
    """Create/update only — is_active is changed via activate/deactivate actions."""

    class Meta(OperationalAreaSerializer.Meta):
        read_only_fields = ['id', 'is_active', 'created_at', 'updated_at']