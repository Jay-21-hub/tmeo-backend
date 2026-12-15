import math

from django.db import models
from django.db.models.functions import Lower

from accounts.models import CustomUser

OPERATIONAL_AREA_DEFAULT_RADIUS_M = 100
OPERATIONAL_AREA_MIN_RADIUS_M = 25
OPERATIONAL_AREA_MAX_RADIUS_M = 5000


class OperationalArea(models.Model):
    """Administrator-managed circular geofence post (center + radius). Soft-deactivated, never hard-deleted via API."""
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True, default='')
    latitude = models.FloatField()
    longitude = models.FloatField()
    radius_meters = models.PositiveIntegerField(default=OPERATIONAL_AREA_DEFAULT_RADIUS_M)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='operational_areas_created',
    )
    updated_by = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='operational_areas_updated',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'operational_areas'
        ordering = ['name']
        indexes = [
            models.Index(fields=['is_active', 'name'], name='idx_op_area_active_name'),
        ]
        constraints = [
            models.UniqueConstraint(
                Lower('name'),
                condition=models.Q(is_active=True),
                name='uniq_operational_area_active_name_ci',
            ),
        ]

    def __str__(self):
        return self.name


class EnforcerLocation(models.Model):

    class StatusChoices(models.TextChoices):
        ACTIVE   = 'active',   'Active'
        ON_BREAK = 'on_break', 'On Break'
        INACTIVE = 'inactive', 'Inactive'

    enforcer  = models.OneToOneField(
        CustomUser, on_delete=models.CASCADE, related_name='location'
    )
    latitude  = models.FloatField()
    longitude = models.FloatField()
    status    = models.CharField(
        max_length=20,
        choices=StatusChoices.choices,
        default=StatusChoices.ACTIVE
    )
    # Device measurement time is independent of the server write time.
    captured_at = models.DateTimeField(null=True, blank=True)
    signed_off_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Tracks how long an on-duty enforcer has been outside the Lucena radius and when the last alert fired, for the 15-minute cooldown.
    geofence_outside_since = models.DateTimeField(null=True, blank=True)
    geofence_last_alert_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'enforcer_locations'

    def __str__(self):
        return f'{self.enforcer.full_name} - {self.status}'


class EnforcerSchedule(models.Model):
    enforcer      = models.ForeignKey(
        CustomUser, on_delete=models.PROTECT,
        related_name='schedules',
        limit_choices_to={'role': CustomUser.Role.ENFORCER}
    )
    date          = models.DateField()
    shift_start   = models.TimeField()
    shift_end     = models.TimeField()
    break_start   = models.TimeField(null=True, blank=True)
    break_end     = models.TimeField(null=True, blank=True)
    assigned_area = models.CharField(max_length=200)
    # Geofence (TASK-GEO-02): nullable until a later task wires scheduling snapshots.
    operational_area = models.ForeignKey(
        OperationalArea, on_delete=models.PROTECT, null=True, blank=True,
        related_name='schedules',
    )
    geofence_center_lat = models.FloatField(null=True, blank=True)
    geofence_center_lng = models.FloatField(null=True, blank=True)
    geofence_radius_meters = models.PositiveIntegerField(null=True, blank=True)
    geofence_area_name = models.CharField(max_length=200, blank=True, default='')
    notes         = models.TextField(blank=True)
    created_by    = models.ForeignKey(
        CustomUser, on_delete=models.PROTECT, null=True,
        related_name='schedules_created'
    )
    created_at    = models.DateTimeField(auto_now_add=True)
    updated_at    = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'enforcer_schedules'
        unique_together = ['enforcer', 'date']
        ordering        = ['date', 'shift_start']
        indexes         = [
            models.Index(fields=['enforcer', 'date'], name='idx_sched_enforcer_date'),
            models.Index(fields=['date'],             name='idx_sched_date'),
            models.Index(fields=['assigned_area'],    name='idx_sched_area'),
        ]

    def __str__(self):
        return f'{self.enforcer.full_name} — {self.date} ({self.shift_start} - {self.shift_end})'

    def has_valid_geofence_snapshot(self):
        """True only when every snapshot field forms a complete, finite boundary."""
        name = (self.geofence_area_name or '').strip()
        if not name or self.geofence_radius_meters is None:
            return False
        lat, lng = self.geofence_center_lat, self.geofence_center_lng
        if lat is None or lng is None:
            return False
        if not all(math.isfinite(v) for v in (lat, lng)):
            return False
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return False
        r = self.geofence_radius_meters
        return OPERATIONAL_AREA_MIN_RADIUS_M <= r <= OPERATIONAL_AREA_MAX_RADIUS_M


class AssignedAreaGeofenceState(models.Model):
    """
    Durable outside-verification streak for schedule snapshot boundaries (GEO-05).
    One row per (enforcer, schedule). Not used for city-wide Lucena geofence.
    """
    enforcer = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name='assigned_geofence_states',
    )
    schedule = models.ForeignKey(
        EnforcerSchedule, on_delete=models.CASCADE, related_name='assigned_geofence_state',
    )
    boundary_lat = models.FloatField()
    boundary_lng = models.FloatField()
    boundary_radius_m = models.PositiveIntegerField()
    boundary_name = models.CharField(max_length=200)
    outside_verification_count = models.PositiveSmallIntegerField(default=0)
    # True only after a verified inside reading for this assignment snapshot.
    has_verified_entry = models.BooleanField(default=False)
    last_fix_fingerprint = models.CharField(max_length=128, blank=True, default='')
    last_fix_captured_at = models.DateTimeField(null=True, blank=True)
    compliance = models.CharField(max_length=48, default='INSIDE')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'assigned_area_geofence_states'
        constraints = [
            models.UniqueConstraint(
                fields=['enforcer', 'schedule'],
                name='uniq_assigned_geofence_enforcer_schedule',
            ),
        ]
        indexes = [
            models.Index(fields=['enforcer', 'schedule'], name='idx_agf_enf_sched'),
        ]

class AssignedAreaIncident(models.Model):
    """Observation-based incident history, separate from city-radius alerts."""
    class Category(models.TextChoices):
        OUTSIDE = 'outside', 'Outside assigned area'
        GPS_UNAVAILABLE = 'gps_unavailable', 'GPS unavailable'

    class Reason(models.TextChoices):
        INITIAL_OUTSIDE = 'initial_outside', 'Not yet in assigned area'
        AFTER_ENTRY = 'after_entry', 'Outside after verified entry'
        UNAVAILABLE = 'unavailable', 'Reliable GPS unavailable'

    class Closure(models.TextChoices):
        INSIDE = 'inside', 'Verified inside'
        GPS_RESTORED = 'gps_restored', 'Reliable GPS restored'
        BREAK = 'break', 'Break / duty interruption'
        DUTY_ENDED = 'duty_ended', 'Duty ended or schedule removed'
        ASSIGNMENT_CHANGED = 'assignment_changed', 'Assignment changed'
        SIGN_OFF = 'sign_off', 'Tracking signed off'

    enforcer = models.ForeignKey(CustomUser, on_delete=models.PROTECT,
                                 related_name='assigned_area_incidents')
    schedule = models.ForeignKey(EnforcerSchedule, on_delete=models.SET_NULL,
                                 null=True, blank=True, related_name='geofence_incidents')
    schedule_reference = models.PositiveBigIntegerField(editable=False)
    schedule_date = models.DateField(editable=False)
    enforcer_name = models.CharField(max_length=150, editable=False)
    enforcer_id_number = models.CharField(max_length=50, editable=False)
    boundary_name = models.CharField(max_length=200, editable=False)
    boundary_lat = models.FloatField(editable=False)
    boundary_lng = models.FloatField(editable=False)
    boundary_radius_m = models.PositiveIntegerField(editable=False)
    category = models.CharField(max_length=24, choices=Category.choices)
    reason = models.CharField(max_length=24, choices=Reason.choices)
    opened_at = models.DateTimeField()
    # GPS capture time, not an assertion of continuous physical presence.
    last_observed_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    close_reason = models.CharField(max_length=24, choices=Closure.choices, blank=True, default='')

    class Meta:
        db_table = 'assigned_area_incidents'
        ordering = ['-opened_at', '-pk']
        constraints = [models.UniqueConstraint(
            fields=['schedule_reference', 'category'],
            condition=models.Q(closed_at__isnull=True),
            name='uniq_open_assigned_incident',
        )]
        indexes = [models.Index(fields=['enforcer', 'closed_at'], name='idx_agf_incident_open')]
