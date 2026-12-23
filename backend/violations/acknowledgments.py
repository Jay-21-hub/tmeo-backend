"""Payment preparation and acknowledgment history, independent of settlement."""
import hashlib
import json
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError

from accounts.identity import snapshot_fields
from accounts.models import CustomUser
from audit.utils import log_action
from .models import AcknowledgmentPrintEvent
from .models import AcknowledgmentRequest, PaymentAcknowledgment, TreasuryPersonnel, Violation


class PaymentConflict(APIException):
    status_code = 409
    default_detail = 'Assessment changed. Reload before continuing.'


def authoritative_penalty(violation):
    """Imported and itemless records retain their ticket-level fine."""
    if violation.source != Violation.Source.IMPORTED:
        items = list(violation.items.all())
        if items:
            return sum((i.penalty_amount_snapshot for i in items), Decimal('0'))
    return violation.penalty_amount or Decimal('0')


def require_actionable(violation):
    # Call after acquiring the ticket lock so a concurrent review is visible.
    state = violation.disputes.first()
    if state and state.status == 'open':
        raise PaymentConflict('Assessment and payment are on hold during administrative review.')
    if state and state.decision == 'declined':
        raise PaymentConflict('This violation was declined. No payment is due.')


def require_owner(violation, actor):
    require_actionable(violation)
    if violation.locked_by_id and violation.locked_by_id != actor.pk:
        raise PaymentConflict('Another employee owns this assessment.')


def locked_for_edit(instance, actor):
    try:
        row = Violation.objects.select_for_update().get(pk=instance.pk)
    except Violation.DoesNotExist:
        raise NotFound('Violation no longer available.')
    if row.updated_at != instance.updated_at or row.status != instance.status:
        raise PaymentConflict()
    require_owner(row, actor)
    return row


def _digest(values):
    encoded = json.dumps(values, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _basis(v):
    return {
        'original_violation_id': v.pk,
        'ovr_number': v.ovr_number,
        'motorist_name': v.violator_name,
        'plate_number': v.plate_number,
        'amount_received': authoritative_penalty(v),
    }


def document_fingerprint(v, snapshot):
    return _digest({
        **snapshot,
        'amount_received': format(snapshot['amount_received'], '.2f'),
        'source': v.source,
        'items': sorted((i.violation_type_id, format(i.penalty_amount_snapshot, '.2f'))
                        for i in v.items.all()),
    })


def _audit(doc, actor, event, when, request, **metadata):
    log_action(
        user=actor, action='CREATE' if event == 'ACKNOWLEDGMENT_GENERATED' else 'UPDATE',
        module='Payment Acknowledgment', description=event, request=request,
        target_type='PaymentAcknowledgment', target_id=doc.pk,
        details={'event': event, 'reference': str(doc.reference), 'revision': doc.revision,
                 'violation_id': doc.original_violation_id, 'at': when.isoformat(),
                 'reason': doc.invalidation_reason, **metadata},
    )


def _current(v):
    return PaymentAcknowledgment.objects.select_for_update().filter(
        violation=v, invalidated_at=None, consumed_at=None,
    ).first()


def _invalidate(doc, actor, reason, request):
    when = timezone.now()
    # The public manager refuses arbitrary document updates. Only transition
    # the locked current row, without writing back any snapshot columns.
    changed = PaymentAcknowledgment._base_manager.filter(
        pk=doc.pk, invalidated_at=None, consumed_at=None,
    ).update(invalidated_at=when, invalidation_reason=reason)
    if changed != 1:
        raise PaymentConflict()
    doc.invalidation_reason = reason
    doc.invalidated_at = when
    _audit(doc, actor, 'ACKNOWLEDGMENT_INVALIDATED', when, request)


def invalidate_for_dispute(v, actor, request):
    doc = _current(v)
    if doc:
        _invalidate(doc, actor, 'dispute_opened', request)


def invalidate_if_changed(v, actor, request=None):
    """Called under the parent lock after an edit or legacy settlement."""
    doc = _current(v)
    if not doc:
        return
    if v.status != Violation.Status.PROCESSING:
        _invalidate(doc, actor, 'processing_ended', request)
        return
    if not _matches_snapshot(v, doc):
        _invalidate(doc, actor, 'assessment_changed', request)


def _matches_snapshot(v, doc):
    snapshot = dict(_basis(v), or_number=doc.or_number,
                    treasury_personnel_id=doc.treasury_personnel_id,
                    treasury_name_snapshot=doc.treasury_name_snapshot,
                    treasury_position_snapshot=doc.treasury_position_snapshot)
    return document_fingerprint(v, snapshot) == doc.fingerprint


def _actor(user):
    if not getattr(user, 'is_authenticated', False) or not user.pk:
        raise PermissionDenied()
    try:
        return CustomUser.objects.select_for_update().get(
            pk=user.pk, is_active=True, role__in=('staff', 'admin'),
        )
    except CustomUser.DoesNotExist:
        raise PermissionDenied()


def _receipt(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 50 or not value.strip().isprintable():
        raise ValidationError({'or_number': 'Enter a Treasury receipt number of up to 50 characters.'})
    return value.strip()


def _personnel(pk):
    if pk in (None, ''):
        return None
    if type(pk) not in (int, str) or not str(pk).isascii() or not str(pk).isdigit() or len(str(pk)) > 19:
        raise ValidationError({'received_by_personnel': 'Invalid Treasury personnel.'})
    if int(pk) > 9223372036854775807:
        raise ValidationError({'received_by_personnel': 'Invalid Treasury personnel.'})
    person = TreasuryPersonnel.objects.select_for_update().filter(pk=int(pk), is_active=True).first()
    if not person:
        raise ValidationError({'received_by_personnel': 'Choose active Treasury personnel.'})
    return person


@transaction.atomic
def generate_acknowledgment(*, actor, violation_id, expected_updated_at, or_number, request_id,
                            received_by_personnel=None, amount_received=None, expected_revision=0, request=None):
    """Use the version returned by the last assessment save. Never settle here."""
    actor = _actor(actor)
    try:
        key = UUID(str(request_id))
    except ValueError:
        raise ValidationError({'request_id': 'A UUID is required.'})
    try:
        v = Violation.objects.select_for_update().prefetch_related('items').get(pk=violation_id)
    except Violation.DoesNotExist:
        raise NotFound('Violation not found.')
    if v.status != Violation.Status.PROCESSING or v.updated_at != expected_updated_at:
        raise PaymentConflict()
    require_owner(v, actor)
    if v.locked_by_id is None:
        # Explicit claim via the queue returns a version for issuance. Do not
        # let an old form silently acquire another employee's released work.
        raise PaymentConflict('Claim this assessment before preparing a document.')

    receipt = _receipt(or_number)
    person = _personnel(received_by_personnel)
    amount = None
    if amount_received is not None:
        amount = serializers.DecimalField(max_digits=10, decimal_places=2).run_validation(amount_received)
    request_hash = _digest({
        'violation': v.pk, 'or_number': receipt, 'personnel': person.pk if person else None,
        'amount': str(amount) if amount is not None else None,
    })
    # The actor lock serializes even cross-violation reuse of a request UUID.
    retry = AcknowledgmentRequest.objects.filter(actor=actor, request_id=key).first()
    if retry and retry.request_hash != request_hash:
        raise PaymentConflict('Request identifier already used for different details.')

    snapshot = dict(_basis(v), or_number=receipt, treasury_personnel_id=person.pk if person else None,
                    treasury_name_snapshot=person.full_name if person else '',
                    treasury_position_snapshot=person.position if person else '')
    due = snapshot['amount_received']
    if not due.is_finite() or due <= 0 or due > Decimal('99999999.99') or (amount is not None and amount != due):
        raise ValidationError({'amount_received': 'A positive, exact full settlement amount is required.'})
    fingerprint = document_fingerprint(v, snapshot)
    doc = _current(v)
    if retry:
        if not doc or doc.pk != retry.acknowledgment_id or doc.fingerprint != fingerprint:
            raise PaymentConflict('This document is no longer current.')
        return doc
    if doc and doc.fingerprint != fingerprint:
        if doc.revision != expected_revision:
            raise PaymentConflict('Reload the current revision before replacing it.')
        _invalidate(doc, actor, 'document_changed', request)
        doc = None
    if doc is None:
        last = PaymentAcknowledgment.objects.filter(original_violation_id=v.pk).order_by(
            '-revision').values_list('revision', flat=True).first()
        doc = PaymentAcknowledgment.objects.create(
            violation=v, revision=(last or 0) + 1, generated_by=actor,
            fingerprint=fingerprint, **snapshot, **snapshot_fields(actor, 'generator'),
        )
        _audit(doc, actor, 'ACKNOWLEDGMENT_GENERATED', doc.generated_at, request)
    AcknowledgmentRequest.objects.create(
        actor=actor, request_id=key, acknowledgment=doc, request_hash=request_hash,
    )
    return doc


@transaction.atomic
def inspect_acknowledgment(*, actor, violation_id, reference):
    """Authorized historical inspection. No printing or issuance side effects."""
    _actor(actor)
    try:
        doc = PaymentAcknowledgment.objects.get(original_violation_id=violation_id, reference=UUID(str(reference)))
    except (ValueError, PaymentAcknowledgment.DoesNotExist):
        raise NotFound('Acknowledgment not found.')
    return document_data(doc)


def document_data(doc):
    state = 'invalidated' if doc.invalidated_at else 'consumed' if doc.consumed_at else 'current'
    return {
        'status': state, 'violation_id': doc.original_violation_id,
        'received_by_personnel': doc.treasury_personnel_id,
        'print_confirmed': _print_logs(doc).filter(event=PRINT_RESULTS['confirmed']).exists(),
        'print_requested': _print_logs(doc).filter(event__in=PRINT_REQUESTS).exists(),
        'verified_at': doc.verified_at,
        'archived': doc.archived_violation_id is not None,
        'reference': str(doc.reference), 'revision': doc.revision,
        'display_reference': f"TMEO-ACK-{timezone.localtime(doc.generated_at, ZoneInfo('Asia/Manila')).year}-{doc.pk:06d}",
        'ovr_number': doc.ovr_number, 'motorist_name': doc.motorist_name,
        'plate_number': doc.plate_number, 'or_number': doc.or_number,
        'amount_received': format(doc.amount_received, '.2f'), 'received_by': '',
        'generated_at': timezone.localtime(doc.generated_at, ZoneInfo('Asia/Manila')).isoformat(),
        'invalidated_at': doc.invalidated_at, 'consumed_at': doc.consumed_at,
    }


PRINT_REQUESTS = ('ACKNOWLEDGMENT_PRINT_REQUESTED', 'ACKNOWLEDGMENT_REPRINT_REQUESTED')
PRINT_RESULTS = {
    'closed': 'ACKNOWLEDGMENT_PRINT_DIALOG_CLOSED',
    'confirmed': 'ACKNOWLEDGMENT_PRINT_CONFIRMED',
    'cancelled': 'ACKNOWLEDGMENT_PRINT_CANCELLED',
    'failed': 'ACKNOWLEDGMENT_PRINT_FAILED',
}


def _print_logs(doc):
    return AcknowledgmentPrintEvent.objects.filter(acknowledgment=doc)


def _record_print(doc, actor, request, attempt_id, event):
    # Actor and parent locks serialize retries. Each physical attempt uses
    # one UUID across request, dialog closure and the staff decision.
    logs = _print_logs(doc)
    prior = set(logs.filter(actor=actor, attempt_id=attempt_id).values_list('event', flat=True))
    if event == 'requested':
        if prior:
            if prior.issubset(PRINT_REQUESTS):
                return
            raise PaymentConflict('Print attempt already finished. Start a new attempt.')
        name = PRINT_REQUESTS[1] if logs.filter(event__in=PRINT_REQUESTS).exists() else PRINT_REQUESTS[0]
    else:
        name = PRINT_RESULTS[event]
        if name in prior:
            return
        if not prior.intersection(PRINT_REQUESTS) or prior.intersection(
                {PRINT_RESULTS[k] for k in ('confirmed', 'cancelled', 'failed')}):
            raise PaymentConflict('Print attempt missing or already finished.')
        if event in ('confirmed', 'cancelled') and PRINT_RESULTS['closed'] not in prior:
            raise PaymentConflict('Close the print dialog first.')
    now = timezone.now()
    AcknowledgmentPrintEvent.objects.create(acknowledgment=doc, actor=actor, event=name,
                                           attempt_id=attempt_id, occurred_at=now)
    _audit(doc, actor, name, now, request, attempt_id=str(attempt_id))


@transaction.atomic
def access_document(*, request, violation_id, reference=None, revision=None, event=None, attempt_id=None):
    actor = _actor(request.user)
    v = Violation.objects.select_for_update().filter(pk=violation_id).first()
    if reference is None:
        if not v:
            raise NotFound('Violation not found.')
        require_owner(v, actor)
        doc = _current(v)
    else:
        doc = PaymentAcknowledgment.objects.select_for_update().filter(
            original_violation_id=violation_id, reference=reference).first()
        if doc and doc.violation_id:
            if not v or v.pk != doc.violation_id:
                raise NotFound('Violation not found.')
            require_owner(v, actor)
    if not doc:
        raise NotFound('Acknowledgment not found.')
    if revision is not None and doc.revision != revision:
        raise PaymentConflict()
    if doc.invalidated_at or doc.consumed_at or doc.archived_violation_id:
        if event and doc.consumed_at and event != 'invalidate':
            _record_print(doc, actor, request, attempt_id, event)
        elif event:
            raise PaymentConflict('This acknowledgment is no longer current.')
        return document_data(doc)
    if v.status != Violation.Status.PROCESSING or v.locked_by_id != actor.pk:
        raise PaymentConflict('Claim the processing assessment first.')
    if event == 'invalidate':
        _invalidate(doc, actor, 'staff_invalidated', request)
    elif not _matches_snapshot(v, doc):
        raise PaymentConflict()
    elif event:
        _record_print(doc, actor, request, attempt_id, event)
    return document_data(doc)
