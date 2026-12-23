from django.db import models
from accounts.models import CustomUser
from accounts.identity import SnapshotSource, snapshot_fields


class Notification(models.Model):
    class Type(models.TextChoices):
        VIOLATION_DISPUTE = 'violation_dispute', 'Violation Dispute'
        ENFORCER_ON_DUTY      = 'enforcer_on_duty',      'Enforcer On Duty'
        ENFORCER_OUT_OF_ZONE  = 'enforcer_out_of_zone',  'Enforcer Out of Zone'
        ENFORCER_IN_ZONE      = 'enforcer_in_zone',      'Enforcer In Zone'
        ENFORCER_GPS_UNAVAILABLE = 'enforcer_gps_unavailable', 'Enforcer GPS Unavailable'
        ENFORCER_GPS_RESTORED = 'enforcer_gps_restored', 'Enforcer GPS Restored'
        NEW_VIOLATION         = 'new_violation',         'New Violation Submitted'
        VIOLATION_PAID        = 'violation_paid',        'Violation Paid'
        PENDING_TOO_LONG      = 'pending_too_long',      'Pending Too Long'
        # Personal schedule notices; recipient_user is set.
        DUTY_ASSIGNED         = 'duty_assigned',         'Duty Assigned'
        DUTY_UPDATED          = 'duty_updated',          'Duty Updated'
        DUTY_REMOVED          = 'duty_removed',          'Duty Removed'

    class Target(models.TextChoices):
        ADMIN    = 'admin',    'Admin'
        STAFF    = 'staff',    'Staff'
        ENFORCER = 'enforcer', 'Enforcer'

    recipient_role = models.CharField(max_length=20, choices=Target.choices)
    # Null broadcasts to the role with shared read state; a set user is the only recipient, unlike related_user who is only the actor.
    recipient_user = models.ForeignKey(
        CustomUser, on_delete=models.PROTECT,
        null=True, blank=True, related_name='received_notifications',
        db_index=True,
    )
    notif_type     = models.CharField(max_length=50, choices=Type.choices)
    title          = models.CharField(max_length=200)
    message        = models.TextField()
    is_read        = models.BooleanField(default=False)
    related_user   = models.ForeignKey(
        CustomUser, on_delete=models.PROTECT,
        null=True, blank=True, related_name='triggered_notifications'
    )
    related_violation_id = models.CharField(max_length=20, blank=True)

    # Freezes the actor's name, role, and ID when the notice was raised.
    actor_name_snapshot = models.CharField(max_length=150, null=True, blank=True, editable=False)
    actor_role_snapshot = models.CharField(
        max_length=20, choices=CustomUser.Role.choices, null=True, blank=True, editable=False,
    )
    actor_id_number_snapshot = models.CharField(max_length=50, null=True, blank=True, editable=False)
    actor_snapshot_source = models.CharField(
        max_length=10, choices=SnapshotSource.choices, default=SnapshotSource.UNKNOWN, editable=False,
    )
    created_at     = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'notifications'
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        # On first save, copies the actor from related_user so later edits such as marking read cannot rewrite it.
        if self._state.adding and self.related_user_id and \
                self.actor_snapshot_source == SnapshotSource.UNKNOWN:
            for field, value in snapshot_fields(self.related_user, 'actor').items():
                setattr(self, field, value)
            update_fields = kwargs.get('update_fields')
            if update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {
                    'actor_name_snapshot', 'actor_role_snapshot',
                    'actor_id_number_snapshot', 'actor_snapshot_source',
                }
        super().save(*args, **kwargs)

    def __str__(self):
        return f'[{self.recipient_role}] {self.title}'
