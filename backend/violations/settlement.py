"""Acknowledgment verification inside ConfirmPaymentView's payment transaction."""
import json
from uuid import UUID

from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer

from .acknowledgments import (
    PRINT_RESULTS, PaymentConflict, _actor, _audit, _current, _digest,
    _matches_snapshot, _print_logs, _receipt,
)
from .models import PaymentAcknowledgment, PaymentConfirmation


def parse_uuid(value):
    if not isinstance(value, str):
        raise ValidationError('A UUID is required.')
    try:
        return UUID(value)
    except ValueError:
        raise ValidationError('Invalid UUID.')


def replay(actor, pk, key, digest=None):
    prior = PaymentConfirmation.objects.select_related('acknowledgment').filter(
        actor=actor, request_id=key).first()
    if prior:
        if prior.acknowledgment.original_violation_id != pk or (
                digest is not None and digest != prior.request_hash):
            raise PaymentConflict('Confirmation identifier already used for another request.')
        return prior.result


class Settlement:
    """Serialize all attempts by this employee before locking the parent ticket."""
    def __init__(self, request, pk):
        self.actor = _actor(request.user)
        self.request = request
        body = request.data
        self.proof = body.get('acknowledgment')
        if not isinstance(self.proof, dict):
            raise PaymentConflict('A current printed acknowledgment is required.')
        self.key = parse_uuid(self.proof.get('request_id'))
        self.digest = _digest({'violation_id': pk, 'body': body})
        self.result = replay(self.actor, pk, self.key, self.digest)

    def verify(self, violation, amount, personnel):
        body, proof = self.request.data, self.proof
        if violation.locked_by_id != self.actor.pk:
            raise PaymentConflict('Claim the assessment before confirmation.')
        doc = _current(violation)
        if (not doc or doc.reference != parse_uuid(proof.get('reference'))
                or type(proof.get('revision')) is not int or proof['revision'] != doc.revision
                or doc.verified_at or doc.original_violation_id != violation.pk):
            raise PaymentConflict('Reload the current acknowledgment.')
        if not _print_logs(doc).filter(event=PRINT_RESULTS['confirmed']).exists():
            raise PaymentConflict('Confirm physical printing first.')
        if (not _matches_snapshot(violation, doc) or doc.amount_received != amount
                or _receipt(body.get('or_number')) != doc.or_number):
            raise PaymentConflict('Assessment or receipt changed. Review the slip.')
        if (doc.treasury_personnel_id != (personnel.pk if personnel else None)
                or (personnel and (personnel.full_name != doc.treasury_name_snapshot
                                   or personnel.position != doc.treasury_position_snapshot))):
            raise PaymentConflict('Treasury personnel changed. Prepare a new slip.')
        if set(body) - {'acknowledgment', 'received_by_personnel', 'or_number', 'amount_paid'}:
            raise ValidationError('Unsupported payment fields.')
        if 'amount_paid' in body:
            supplied = serializers.DecimalField(max_digits=10, decimal_places=2).run_validation(body['amount_paid'])
            if supplied != amount:
                raise ValidationError('Only the full assessed amount may be paid.')
        if (set(proof) != {'reference', 'revision', 'treasury_verified', 'signed_slip_verified', 'request_id'}
                or proof.get('treasury_verified') is not True or proof.get('signed_slip_verified') is not True):
            raise ValidationError('Both staff attestations are required.')
        self.doc = doc

    def consume(self, when):
        changed = PaymentAcknowledgment._base_manager.filter(
            pk=self.doc.pk, verified_at=None, consumed_at=None, invalidated_at=None,
            violation_id=self.doc.original_violation_id,
        ).update(verified_by=self.actor, verified_at=when, consumed_at=when)
        if changed != 1:
            raise PaymentConflict()
        _audit(self.doc, self.actor, 'ACKNOWLEDGMENT_VERIFIED', when, self.request,
               treasury_verified=True, signed_slip_verified=True, request_id=str(self.key))
        _audit(self.doc, self.actor, 'ACKNOWLEDGMENT_CONSUMED', when, self.request, request_id=str(self.key))

    def save_result(self, data):
        PaymentConfirmation.objects.create(
            actor=self.actor, acknowledgment=self.doc, request_id=self.key, request_hash=self.digest,
            treasury_verified=True, signed_slip_verified=True, result=json.loads(JSONRenderer().render(data)),
        )
