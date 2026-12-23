import uuid

from django.db import models
from django.db.models.functions import Lower
from accounts.models import CustomUser
from accounts.identity import SnapshotSource


class ViolationType(models.Model):
    class Category(models.TextChoices):
        SAFETY = 'safety', 'Safety Violation'
        TRAFFIC = 'traffic', 'Traffic Violation'
        OTHER = 'other', 'Other'

    class VehicleCategory(models.TextChoices):
        # Same keys as VehicleBrandModel.Category.
        MOTORCYCLE = 'motorcycle', 'Motorcycles'
        CAR        = 'car',        'Cars'
        PUV        = 'puv',        'Public Utility Vehicles'
        TRUCK      = 'truck',      'Trucks & Heavy Vehicles'
        SPECIAL    = 'special',    'Special/ Other'

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=200)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.TRAFFIC)
    penalty_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    description = models.TextField(blank=True)
    legal_reference = models.CharField(max_length=250, blank=True, default='')
    legal_section = models.CharField(max_length=250, blank=True, default='')
    legal_source_url = models.URLField(max_length=500, blank=True, default='')
    is_active = models.BooleanField(default=True)
    # Blank means this violation is not tied to one vehicle type yet and is offered for every type.
    vehicle_category = models.CharField(
        max_length=20, choices=VehicleCategory.choices, blank=True, default=''
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['code']

    def __str__(self):
        return f"{self.code} - {self.name}"

class ViolationTypeFine(models.Model):
    """Records each fine change so an offline OVR is priced with the fine in force when it was issued."""
    violation_type = models.ForeignKey(
        ViolationType, on_delete=models.CASCADE, related_name='fine_history'
    )
    penalty_amount = models.DecimalField(max_digits=10, decimal_places=2)
    effective_from = models.DateTimeField(db_index=True)
    changed_by = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-effective_from', '-id']

    def __str__(self):
        return f"{self.violation_type.code}: {self.penalty_amount} from {self.effective_from}"


class Violation(models.Model):
    class Status(models.TextChoices):
        PENDING    = 'pending',    'Pending'
        PROCESSING = 'processing', 'Processing'
        PAID       = 'paid',       'Paid'

    class Source(models.TextChoices):
        """Enforcer OVRs need a booklet number, walk-ins must not invent one, and imports have no issuing enforcer and no real item-level fine."""
        ENFORCER_OVR  = 'enforcer_ovr',  'Enforcer-Issued OVR'
        STAFF_WALK_IN = 'staff_walk_in', 'Staff Walk-in Complaint'
        IMPORTED      = 'imported',      'Admin Excel Import'

    source = models.CharField(
        max_length=20, choices=Source.choices, default=Source.ENFORCER_OVR,
        help_text='How this record was created: Enforcer OVR vs Staff walk-in.'
    )

    violator_name = models.CharField(max_length=200)
    license_number = models.CharField(max_length=50, blank=True)
    license_status = models.CharField(max_length=20, choices=[('confiscated','Confiscated'),('not_confiscated','Not Confiscated'),('other_documents','Other Documents')], default='not_confiscated')

    class ConfiscatedDocument(models.TextChoices):
        """INTERNAL record field only — never printed on the Assessment Form."""
        DRIVERS_LICENSE = 'drivers_license', "Driver's License"
        BIR             = 'bir',             'BIR-related ID/document'
        UMID            = 'umid',            'UMID'
        COMPANY_ID      = 'company_id',      'Company ID'
        PHILHEALTH      = 'philhealth',      'PhilHealth ID'
        OTHERS          = 'others',          'Others'

    # License numbers stay in license_number; every other confiscated document uses confiscated_document_number.
    confiscated_document_type = models.CharField(
        max_length=20, choices=ConfiscatedDocument.choices, blank=True, default='',
    )
    confiscated_document_name = models.CharField(
        max_length=100, blank=True, default='',
        help_text='Custom document name — required when the type is Others.',
    )
    confiscated_document_number = models.CharField(
        max_length=50, blank=True, default='',
        help_text='Document / Reference Number for non-license documents.',
    )
    plate_number = models.CharField(max_length=20, blank=True)
    registration_number = models.CharField(max_length=50, blank=True)
    vehicle_type = models.CharField(max_length=100, blank=True)
    vehicle_brand = models.CharField(max_length=100, blank=True)
    vehicle_model = models.CharField(max_length=100, blank=True)

    class VehicleUse(models.TextChoices):
        """Matches the Private or Public checkbox on the printed OVR."""
        PRIVATE = 'private', 'Private'
        PUBLIC  = 'public',  'Public'

    vehicle_use = models.CharField(
        max_length=10, choices=VehicleUse.choices, blank=True,
        help_text='Private or Public use, as checked on the printed OVR.'
    )
    address = models.TextField(blank=True)
    ovr_number = models.CharField(max_length=50, blank=True)

    # Client idempotency key for offline OVR retries; null on normal submissions so the unique constraint does not collide.
    client_offline_id = models.CharField(
        max_length=100, null=True, blank=True, unique=True, db_index=True,
        help_text='Client-generated idempotency key for offline-queued OVR submissions.'
    )

    location = models.CharField(max_length=300, blank=True)
    latitude  = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    date_issued = models.DateTimeField()
    remarks = models.TextField(blank=True)

    penalty_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    enforcer = models.ForeignKey(
        CustomUser, on_delete=models.PROTECT, null=True, blank=True,
        related_name='violations_filed'
    )
    # Admin who uploaded an Excel import; not the issuing enforcer and not counted as enforcement.
    imported_by = models.ForeignKey(
        CustomUser, on_delete=models.PROTECT, null=True, blank=True,
        related_name='violations_imported',
        help_text='Admin who bulk-imported this record (source=imported). Not the issuing enforcer.'
    )
    # Freezes who the apprehending enforcer was at issue time; imports and walk-ins stay empty.
    enforcer_name_snapshot      = models.CharField(max_length=150, null=True, blank=True, editable=False)
    enforcer_role_snapshot      = models.CharField(
        max_length=20, choices=CustomUser.Role.choices, null=True, blank=True, editable=False,
    )
    enforcer_id_number_snapshot = models.CharField(max_length=50, null=True, blank=True, editable=False)
    enforcer_badge_snapshot     = models.CharField(max_length=50, null=True, blank=True, editable=False)
    enforcer_snapshot_source    = models.CharField(
        max_length=10, choices=SnapshotSource.choices, default=SnapshotSource.UNKNOWN, editable=False,
    )
    # Mirror of the assessor; confirming payment never changes it.
    assessed_by = models.ForeignKey(
        CustomUser, on_delete=models.PROTECT, null=True, blank=True,
        related_name='violations_assessed'
    )
    assessed_at = models.DateTimeField(null=True, blank=True)
    assessment_notes = models.TextField(blank=True)

    locked_by = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='violations_locked',
        help_text='Staff member currently assessing this violation'
    )

    image = models.ImageField(upload_to='violations/', null=True, blank=True)

    is_printed = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Violation #{self.id} - {self.violator_name}"

    def compute_total(self):
        """Recomputes the ticket total from item snapshots, not the live violation-type price."""
        total = self.items.aggregate(
            total=models.Sum('penalty_amount_snapshot')
        )['total'] or 0
        self.penalty_amount = total
        self.save(update_fields=['penalty_amount'])
        return self.penalty_amount


class ViolationDispute(models.Model):
    """A separate review history. Only upheld cases may follow a paid ticket to archive."""
    violation = models.ForeignKey(Violation, related_name='disputes', null=True, on_delete=models.PROTECT)
    archived_violation = models.ForeignKey('database_management.ArchivedViolation',
                                          related_name='disputes', null=True, on_delete=models.PROTECT)
    complaint_reason = models.CharField(max_length=2000)
    remarks = models.CharField(max_length=2000, blank=True)
    submitted_by = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name='submitted_disputes')
    submitted_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=10, choices=[('open', 'Open'), ('resolved', 'Resolved')], default='open')
    reviewed_by = models.ForeignKey(CustomUser, null=True, on_delete=models.PROTECT, related_name='reviewed_disputes')
    decision = models.CharField(max_length=10, blank=True, choices=[('upheld', 'Upheld'), ('declined', 'Declined')])
    resolution_reason = models.CharField(max_length=2000, blank=True)
    resolved_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ['-id']
        constraints = [
            models.UniqueConstraint(fields=['violation'], condition=models.Q(status='open'),
                                    name='one_open_violation_dispute'),
            models.CheckConstraint(name='dispute_ticket_link', condition=(
                models.Q(violation__isnull=False, archived_violation__isnull=True)
                | models.Q(violation__isnull=True, archived_violation__isnull=False, decision='upheld')
            )),
            models.CheckConstraint(name='dispute_review_complete', condition=(
                models.Q(complaint_reason__gt='') & (
                    models.Q(status='open', decision='', reviewed_by__isnull=True,
                             resolution_reason='', resolved_at__isnull=True)
                    | models.Q(status='resolved', decision__in=['upheld', 'declined'],
                               reviewed_by__isnull=False, resolution_reason__gt='',
                               resolved_at__isnull=False, resolved_at__gte=models.F('submitted_at'))
                )
            )),
        ]

    @classmethod
    def with_state(cls, tickets):
        latest = cls.objects.filter(violation_id=models.OuterRef('pk')).annotate(
            state=models.Case(models.When(status='open', then=models.Value('open')),
                              default=models.F('decision'), output_field=models.CharField()))
        return tickets.annotate(dispute_status=models.Subquery(latest.values('state')[:1]))


class ViolationItem(models.Model):
    violation = models.ForeignKey(
        Violation, on_delete=models.CASCADE, related_name='items'
    )
    violation_type = models.ForeignKey(
        ViolationType, on_delete=models.PROTECT, related_name='violation_items'
    )
    # Fine at the moment the item was added; later edits to the violation type do not change it.
    penalty_amount_snapshot = models.DecimalField(
        max_digits=10, decimal_places=2, default=0
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('violation', 'violation_type')

    def __str__(self):
        return f"Violation #{self.violation_id} → {self.violation_type.code}"


class VehicleBrandModel(models.Model):
    """Brand and model catalog grouped only by vehicle category, after the old intermediate type table was removed."""
    class Category(models.TextChoices):
        MOTORCYCLE = 'motorcycle', 'Motorcycles'
        CAR        = 'car',        'Cars'
        PUV        = 'puv',        'Public Utility Vehicles'
        TRUCK      = 'truck',      'Trucks & Heavy Vehicles'
        SPECIAL    = 'special',    'Special / Other'

    brand = models.CharField(max_length=60)
    model = models.CharField(max_length=100)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.CAR)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['brand', 'model']
        unique_together = ('brand', 'model')

    def __str__(self):
        return f"{self.brand} {self.model}"


class TreasuryPersonnel(models.Model):
    """Pick-list of treasury staff who are not system users; used people are deactivated, not deleted, so old receipts stay intact."""
    full_name  = models.CharField(max_length=150)
    position   = models.CharField(max_length=100, blank=True)
    is_active  = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        CustomUser, on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['full_name']
        constraints = [
            models.UniqueConstraint(
                Lower('full_name'), name='uniq_treasury_personnel_name_ci'
            ),
        ]

    def __str__(self):
        return self.full_name


class Assessment(models.Model):
    """Staff payment record kept separate from the enforcer OVR so assessment never rewrites what the enforcer submitted."""
    violation = models.OneToOneField(
        Violation, on_delete=models.CASCADE, related_name='assessment'
    )

    # Typed by staff from the City Hall booklet; never generated by the system.
    or_number = models.CharField(max_length=50, blank=True)

    penalty      = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    amount_paid  = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    # Event-time name of the treasury receiver, written only at payment confirmation, so later renames do not rewrite the receipt.
    received_by  = models.CharField(max_length=150, blank=True)
    # Database default so older code can still insert rows before this column exists in the app.
    received_by_position = models.CharField(max_length=100, blank=True, db_default='')
    received_by_personnel = models.ForeignKey(
        'TreasuryPersonnel', on_delete=models.PROTECT, null=True, blank=True,
        related_name='assessments_received',
    )
    date_paid    = models.DateField(null=True, blank=True)

    assessed_by  = models.ForeignKey(
        CustomUser, on_delete=models.PROTECT, null=True, blank=True,
        related_name='assessments_made'
    )
    assessed_at  = models.DateTimeField(null=True, blank=True)
    # Freezes the assessor at assessment time and is never updated when payment is confirmed.
    assessor_name_snapshot      = models.CharField(max_length=150, null=True, blank=True, editable=False)
    assessor_role_snapshot      = models.CharField(
        max_length=20, choices=CustomUser.Role.choices, null=True, blank=True, editable=False,
    )
    assessor_id_number_snapshot = models.CharField(max_length=50, null=True, blank=True, editable=False)
    assessor_snapshot_source    = models.CharField(
        max_length=10, choices=SnapshotSource.choices, default=SnapshotSource.UNKNOWN, editable=False,
    )
    # Records who confirmed payment, separate from the assessor; the snapshot remains if the account is later removed.
    payment_confirmed_by = models.ForeignKey(
        CustomUser, on_delete=models.PROTECT, null=True, blank=True,
        related_name='payments_confirmed'
    )
    payment_confirmed_at = models.DateTimeField(null=True, blank=True)
    payment_confirmer_name_snapshot      = models.CharField(max_length=150, null=True, blank=True, editable=False)
    payment_confirmer_role_snapshot      = models.CharField(
        max_length=20, choices=CustomUser.Role.choices, null=True, blank=True, editable=False,
    )
    payment_confirmer_id_number_snapshot = models.CharField(max_length=50, null=True, blank=True, editable=False)
    payment_confirmer_snapshot_source    = models.CharField(
        max_length=10, choices=SnapshotSource.choices, default=SnapshotSource.UNKNOWN, editable=False,
    )
    notes        = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Assessment for Violation #{self.violation_id}"


class ViolationEvidence(models.Model):
    """Photo evidence kept off the printed OVR, including when it was captured offline and when the server received it."""
    # May be captured before an OVR exists and is kept if that violation is later deleted.
    violation = models.ForeignKey(
        Violation, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='evidence'
    )
    image = models.ImageField(upload_to='evidence/')

    captured_at        = models.DateTimeField(help_text='Timestamp from the device at the moment of capture.')
    server_received_at = models.DateTimeField(auto_now_add=True, help_text='When this evidence reached the backend.')

    latitude  = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    gps_accuracy = models.FloatField(
        null=True, blank=True,
        help_text='Device-reported GPS accuracy radius in meters at time of capture.'
    )

    # Always the authenticated uploader so a client cannot claim another enforcer's identity.
    captured_by = models.ForeignKey(
        CustomUser, on_delete=models.PROTECT, null=True, blank=True,
        related_name='evidence_captured'
    )

    # When a ticket is archived, its photos are relinked here so they cannot be reattached to a different active ticket.
    archived_violation = models.ForeignKey(
        'database_management.ArchivedViolation', on_delete=models.PROTECT,
        null=True, blank=True, editable=False, related_name='evidence',
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-captured_at']
        constraints = [
            models.CheckConstraint(
                condition=~(models.Q(violation__isnull=False) & models.Q(archived_violation__isnull=False)),
                name='evidence_active_xor_archived_link',
            ),
        ]

    def __str__(self):
        return f"Evidence #{self.id} for Violation #{self.violation_id}"


# Imported last so Violation exists and the confiscation lock is registered.
from .custody_models import LicenseCustody, LicenseCustodyEvent  # noqa: E402,F401

class _DocumentQuerySet(models.QuerySet):
    def _blocked(self, *args, **kwargs):
        raise ValueError('Payment acknowledgment history is protected.')

    delete = update = bulk_update = _raw_delete = _blocked


class _DocumentRecord(models.Model):
    objects = _DocumentQuerySet.as_manager()

    class Meta:
        abstract = True

    def delete(self, *args, **kwargs):
        raise ValueError('Payment acknowledgment history is protected.')

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError('Use the acknowledgment lifecycle service.')
        kwargs['force_insert'] = True
        return super().save(*args, **kwargs)


class PaymentAcknowledgment(_DocumentRecord):
    """Versioned pre-settlement document. Treasury identity is internal only."""
    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    original_violation_id = models.PositiveBigIntegerField()
    violation = models.ForeignKey(Violation, null=True, on_delete=models.PROTECT,
                                  related_name='payment_acknowledgments')
    archived_violation = models.ForeignKey('database_management.ArchivedViolation', null=True,
                                           on_delete=models.PROTECT, related_name='payment_acknowledgments')
    revision = models.PositiveIntegerField()
    ovr_number = models.CharField(max_length=50, blank=True)
    motorist_name = models.CharField(max_length=200)
    plate_number = models.CharField(max_length=20, blank=True)
    or_number = models.CharField(max_length=50)
    amount_received = models.DecimalField(max_digits=10, decimal_places=2)
    treasury_personnel = models.ForeignKey(TreasuryPersonnel, null=True, on_delete=models.PROTECT)
    treasury_name_snapshot = models.CharField(max_length=150, blank=True)
    treasury_position_snapshot = models.CharField(max_length=100, blank=True)
    fingerprint = models.CharField(max_length=64)
    generated_by = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name='+')
    generator_name_snapshot = models.CharField(max_length=150)
    generator_role_snapshot = models.CharField(max_length=20, choices=CustomUser.Role.choices)
    generator_id_number_snapshot = models.CharField(max_length=50)
    generator_snapshot_source = models.CharField(max_length=10, choices=SnapshotSource.choices)
    generated_at = models.DateTimeField(auto_now_add=True)
    invalidated_at = models.DateTimeField(null=True)
    invalidation_reason = models.CharField(max_length=100, blank=True)
    verified_by = models.ForeignKey(CustomUser, null=True, on_delete=models.PROTECT, related_name='+')
    verified_at = models.DateTimeField(null=True)
    consumed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['original_violation_id', 'revision'], name='ack_revision_unique'),
            models.UniqueConstraint(fields=['original_violation_id'],
                                    condition=models.Q(invalidated_at=None, consumed_at=None),
                                    name='ack_one_current'),
            models.CheckConstraint(name='ack_target', condition=(
                models.Q(violation__isnull=False, violation_id=models.F('original_violation_id'),
                         archived_violation__isnull=True)
                | models.Q(violation__isnull=True, archived_violation__isnull=False)
            )),
            models.CheckConstraint(name='ack_values', condition=(
                models.Q(amount_received__gt=0, revision__gt=0) & ~models.Q(or_number='')
            )),
            models.CheckConstraint(name='ack_verification', condition=(
                models.Q(verified_by=None, verified_at=None)
                | models.Q(verified_by__isnull=False, verified_at__isnull=False,
                           verified_at__gte=models.F('generated_at'))
            )),
            models.CheckConstraint(name='ack_consumption', condition=(
                models.Q(consumed_at=None)
                | models.Q(verified_at__isnull=False, consumed_at__gte=models.F('verified_at'),
                           invalidated_at=None)
            )),
            models.CheckConstraint(name='ack_invalidation', condition=(
                models.Q(invalidated_at=None, invalidation_reason='')
                | (models.Q(invalidated_at__isnull=False, invalidated_at__gte=models.F('generated_at'))
                   & ~models.Q(invalidation_reason=''))
            )),
        ]


class AcknowledgmentRequest(_DocumentRecord):
    # Multiple request IDs may legitimately resolve to one unchanged revision.
    actor = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name='+')
    request_id = models.UUIDField()
    acknowledgment = models.ForeignKey(PaymentAcknowledgment, on_delete=models.PROTECT)
    request_hash = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['actor', 'request_id'], name='ack_actor_request_unique'),
        ]


class PreparationRequest(_DocumentRecord):
    """Keep the key even when its ticket has been archived or deleted."""
    actor = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name='+')
    request_id = models.UUIDField()
    original_violation_id = models.PositiveBigIntegerField()
    request_hash = models.CharField(max_length=64)
    version = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['actor', 'request_id'], name='preparation_actor_key'),
        ]


class AcknowledgmentPrintEvent(_DocumentRecord):
    acknowledgment = models.ForeignKey(PaymentAcknowledgment, on_delete=models.PROTECT)
    actor = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name='+')
    attempt_id = models.UUIDField()
    event = models.CharField(max_length=64)
    occurred_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['acknowledgment', 'actor', 'attempt_id', 'event'],
                                    name='ack_print_event_unique'),
        ]


class PaymentConfirmation(_DocumentRecord):
    acknowledgment = models.OneToOneField(PaymentAcknowledgment, on_delete=models.PROTECT)
    actor = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name='+')
    request_id = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    treasury_verified = models.BooleanField()
    signed_slip_verified = models.BooleanField()
    result = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['actor', 'request_id'], name='confirmation_actor_key'),
            models.CheckConstraint(condition=models.Q(treasury_verified=True, signed_slip_verified=True),
                                   name='payment_attestations_required'),
        ]
