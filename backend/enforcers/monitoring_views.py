"""Read-only admin monitoring. GPS presence is not proof of app connectivity."""
from django.utils import timezone
from rest_framework.views import APIView
from rest_framework.response import Response
from accounts.models import CustomUser
from accounts.permissions import IsAdmin
from .models import EnforcerLocation, EnforcerSchedule, AssignedAreaGeofenceState, AssignedAreaIncident
from .duty import resolve_duty, TRACKING_STATES, LIVE_FRESHNESS
from .assigned_geofence import policy, effective_result, result_to_response, snapshot_from_schedule


class AssignedAreaMonitoringView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        now = timezone.now()
        local = timezone.localtime(now)
        cfg = policy()
        users = list(CustomUser.objects.filter(role='enforcer', is_active=True,
                    employment_status=CustomUser.EmploymentStatus.ACTIVE).order_by('full_name', 'pk'))
        ids = [u.pk for u in users]
        schedules = {s.enforcer_id: s for s in EnforcerSchedule.objects.filter(enforcer_id__in=ids, date=local.date())}
        locations = {l.enforcer_id: l for l in EnforcerLocation.objects.filter(enforcer_id__in=ids)}
        states = {(s.enforcer_id, s.schedule_id): s for s in AssignedAreaGeofenceState.objects.filter(schedule_id__in=[s.pk for s in schedules.values()])}
        outside = {i.schedule_reference: i.reason for i in AssignedAreaIncident.objects.filter(schedule_reference__in=[s.pk for s in schedules.values()], category='outside', closed_at__isnull=True)} if cfg['enabled'] else {}
        rows = []
        for user in users:
            schedule = schedules.get(user.pk)
            duty = resolve_duty(schedule, local.time())
            loc = locations.get(user.pk)
            capture = loc.captured_at if loc else None
            tracking = duty['state'] in TRACKING_STATES
            fresh = bool(tracking and capture and now - min(LIVE_FRESHNESS, cfg['freshness'], cfg['unavailable']) <= capture <= now and (not loc.signed_off_at or capture > loc.signed_off_at))
            if fresh and schedule:
                captured_local = timezone.localtime(capture)
                fresh = captured_local.date() == schedule.date and resolve_duty(schedule, captured_local.time())['state'] in TRACKING_STATES
            snap = snapshot_from_schedule(schedule) if schedule and cfg['enabled'] else None
            state = states.get((user.pk, schedule.pk)) if schedule else None
            result = effective_result(schedule, duty['state'], now, state=state)
            # A recent stored decision cannot substitute for a fresh reporting device.
            compliance = result_to_response(result)
            if tracking and duty['state'] == 'on_duty' and snap and not fresh:
                compliance.update(assigned_area_compliance='LOCATION_UNAVAILABLE', gps_fresh=False, gps_reliable=False, outside_verification_count=0)
            rows.append(dict(id=user.pk, name=user.full_name, status=duty['status'],
                gps_presence='reporting' if fresh else ('not_reporting' if tracking else 'not_expected'),
                latitude=loc.latitude if fresh else None, longitude=loc.longitude if fresh else None,
                last_seen=capture, assignment_name=(schedule.assigned_area if schedule else None),
                boundary=dict(latitude=snap[0], longitude=snap[1], radius=snap[2], name=snap[3]) if snap else None,
                incident_reason=outside.get(schedule.pk) if schedule else None, **compliance))
        return Response(dict(enabled=cfg['enabled'], observed_at=now, results=rows))
