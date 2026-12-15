"""Assigned-area incident ledger and in-app notices (GEO-06).

Called within the same transaction/locks as accepted measurements. Notification
rows and incident transitions commit together; an unsuccessful database write
rolls back the transition so a retry cannot silently lose or duplicate it.
No email, push, or city-radius event is generated here.
"""
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from accounts.models import CustomUser
from notifications.models import Notification
from .models import AssignedAreaIncident as Incident, AssignedAreaGeofenceState, EnforcerLocation, EnforcerSchedule
from .duty import ON_DUTY, ON_BREAK, resolve_duty


def _notify(enforcer, notif_type, title, admin_message, personal_message):
    Notification.objects.create(
        recipient_role=Notification.Target.ADMIN, notif_type=notif_type,
        title=title, message=admin_message, related_user=enforcer,
    )
    Notification.objects.create(
        recipient_role=Notification.Target.ENFORCER, recipient_user=enforcer,
        notif_type=notif_type, title=title, message=personal_message,
        related_user=enforcer,
    )


def _close(incident, now, reason):
    incident.closed_at = now
    incident.close_reason = reason
    incident.save(update_fields=['closed_at', 'close_reason'])


def _same_boundary(incident, schedule):
    return (schedule.has_valid_geofence_snapshot()
            and incident.boundary_lat == schedule.geofence_center_lat
            and incident.boundary_lng == schedule.geofence_center_lng
            and incident.boundary_radius_m == schedule.geofence_radius_meters
            and incident.boundary_name == schedule.geofence_area_name.strip())


def reconcile_open_incidents(enforcer, schedule, duty_state, now, *, signed_off=False):
    """Caller holds enforcer/schedule lock (or the evaluator's state lock).

    End an incident when the assignment or monitored duty period is no longer
    applicable. Never send a return-to-area notice without an inside fix.
    """
    from .assigned_geofence import policy, same_duty_period
    if not policy()['enabled']:
        return
    for incident in Incident.objects.select_for_update().filter(enforcer=enforcer, closed_at__isnull=True).order_by('pk'):
        if not schedule or incident.schedule_id != schedule.pk:
            reason = Incident.Closure.DUTY_ENDED
        elif not _same_boundary(incident, schedule):
            reason = Incident.Closure.ASSIGNMENT_CHANGED
        elif duty_state == ON_BREAK:
            reason = Incident.Closure.BREAK
        elif duty_state != ON_DUTY:
            reason = Incident.Closure.DUTY_ENDED
        elif signed_off:
            reason = Incident.Closure.SIGN_OFF
        elif not same_duty_period(schedule, incident.opened_at, now):
            reason = Incident.Closure.BREAK
        else:
            continue
        _close(incident, now, reason)


def _open(schedule, category, reason, now, observed_at=None):
    user = schedule.enforcer
    incident, created = Incident.objects.get_or_create(
        schedule_reference=schedule.pk, category=category, closed_at__isnull=True,
        defaults=dict(schedule=schedule, enforcer=user, schedule_date=schedule.date,
                      enforcer_name=user.full_name, enforcer_id_number=user.id_number or '',
                      boundary_name=schedule.geofence_area_name.strip(),
                      boundary_lat=schedule.geofence_center_lat,
                      boundary_lng=schedule.geofence_center_lng,
                      boundary_radius_m=schedule.geofence_radius_meters,
                      reason=reason, opened_at=now, last_observed_at=observed_at),
    )
    if not created and observed_at and (not incident.last_observed_at or observed_at > incident.last_observed_at):
        incident.last_observed_at = observed_at
        incident.save(update_fields=['last_observed_at'])
    return incident, created


def _gps_unavailable(schedule, now, observed_at=None):
    incident, created = _open(schedule, Incident.Category.GPS_UNAVAILABLE,
                              Incident.Reason.UNAVAILABLE, now, observed_at)
    if created:
        user, area = schedule.enforcer, incident.boundary_name
        _notify(user, Notification.Type.ENFORCER_GPS_UNAVAILABLE, 'GPS Unavailable',
                f'Reliable GPS is unavailable for {user.full_name} at assignment {area}. Location compliance cannot be verified.',
                f'Your location at assignment {area} cannot be verified. Check GPS permission, accuracy and connection.')


def observe(state, schedule, kind, now, captured):
    """Only a new, chronological evaluator reading can change incident state."""
    from .assigned_geofence import (INSIDE, OUTSIDE_CONFIRMED, READING_UNAVAILABLE)
    user = schedule.enforcer
    active = {i.category: i for i in Incident.objects.select_for_update().filter(
        schedule_reference=schedule.pk, closed_at__isnull=True).order_by('pk')}
    gps = active.get(Incident.Category.GPS_UNAVAILABLE)
    outside = active.get(Incident.Category.OUTSIDE)
    if kind == READING_UNAVAILABLE:
        _gps_unavailable(schedule, now, captured)
        return  # Loss of evidence must never imply a return or departure.
    if gps:
        _close(gps, now, Incident.Closure.GPS_RESTORED)
        _notify(user, Notification.Type.ENFORCER_GPS_RESTORED, 'GPS Restored',
                f'Reliable GPS readings resumed for {user.full_name}.', 'Reliable GPS readings have resumed.')
    if state.compliance == OUTSIDE_CONFIRMED:
        reason = Incident.Reason.AFTER_ENTRY if state.has_verified_entry else Incident.Reason.INITIAL_OUTSIDE
        incident, created = _open(schedule, Incident.Category.OUTSIDE, reason, now, captured)
        if created:
            initial = reason == Incident.Reason.INITIAL_OUTSIDE
            title = 'Not Yet in Assigned Area' if initial else 'Outside Assigned Area'
            area = incident.boundary_name
            _notify(user, Notification.Type.ENFORCER_OUT_OF_ZONE, title,
                    f'{user.full_name} is on duty and verified outside assigned area {area} ({incident.boundary_radius_m} m radius).',
                    f'You are on duty and verified outside your assigned area {area}. Please check your assignment.')
    elif state.compliance == INSIDE and outside:
        _close(outside, now, Incident.Closure.INSIDE)
        initial = outside.reason == Incident.Reason.INITIAL_OUTSIDE
        title = 'Arrived in Assigned Area' if initial else 'Returned to Assigned Area'
        _notify(user, Notification.Type.ENFORCER_IN_ZONE, title,
                f'{user.full_name} is now verified inside assigned area {outside.boundary_name}.',
                f'You are now verified inside your assigned area {outside.boundary_name}.')


def sweep_incidents(now=None):
    """Explicit scheduled check for silent devices and ended duty periods.

    This must be invoked periodically by a separate operational scheduler;
    a browser cannot report a GPS fix while closed/offline. No production
    scheduler is installed by GEO-06. One transaction per enforcer.
    """
    from .assigned_geofence import policy, same_duty_period, snapshot_from_schedule, _boundary_matches
    cfg = policy()
    if not cfg['enabled']:
        return 0
    processed = 0
    # Also reconcile open incidents of people whose employment/role has changed.
    active_ids = CustomUser.objects.filter(role='enforcer', is_active=True, employment_status=CustomUser.EmploymentStatus.ACTIVE).values_list('pk', flat=True)
    incident_ids = Incident.objects.filter(closed_at__isnull=True).values_list('enforcer_id', flat=True)
    for pk in sorted(set(active_ids) | set(incident_ids)):
        with transaction.atomic():
            user = CustomUser.objects.select_for_update().get(pk=pk)
            current = now or timezone.now()
            local = timezone.localtime(current)
            schedule = EnforcerSchedule.objects.select_for_update().filter(enforcer=user, date=local.date()).first()
            eligible_user = user.role == 'enforcer' and user.is_active and user.employment_status == CustomUser.EmploymentStatus.ACTIVE
            duty = resolve_duty(schedule if eligible_user else None, local.time())['state']
            reconcile_open_incidents(user, schedule if eligible_user else None, duty, current)
            if duty != ON_DUTY or not schedule.has_valid_geofence_snapshot():
                continue
            # Begin the outage clock at duty/resumption, not at midnight.
            start = schedule.shift_start
            if schedule.break_end and local.time() > schedule.break_end:
                start = max(start, schedule.break_end)
            baseline = timezone.make_aware(datetime.combine(schedule.date, start), local.tzinfo)
            # A newly created/changed assignment also needs a chance to report.
            if schedule.updated_at <= current:
                baseline = max(baseline, schedule.updated_at)
            loc = EnforcerLocation.objects.filter(enforcer=user).first()
            state = AssignedAreaGeofenceState.objects.filter(schedule=schedule, enforcer=user).first()
            if (state and _boundary_matches(state, *snapshot_from_schedule(schedule))
                    and loc and loc.captured_at and same_duty_period(schedule, loc.captured_at, current)
                    and (not loc.signed_off_at or loc.captured_at > loc.signed_off_at)):
                baseline = max(baseline, loc.captured_at)
            if loc and loc.signed_off_at and baseline < loc.signed_off_at <= current:
                baseline = loc.signed_off_at
            if current - baseline >= cfg['unavailable']:
                _gps_unavailable(schedule, current)
            processed += 1
    return processed
