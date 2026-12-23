"""Persist an owned assessment before issuing a slip. Never settle it."""
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from audit.utils import log_action
from .acknowledgment_views import StaffEndpoint
from .acknowledgments import PaymentConflict, _actor, _current, _digest, require_actionable
from .attribution import record_assessor
from .models import PreparationRequest, Violation
from .serializers import ViolationDetailSerializer


class Preparation(serializers.Serializer):
    violation_id = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    expected_updated_at = serializers.DateTimeField(required=False)
    fields = serializers.DictField()


DOCUMENT_FIELDS = {'license_status', 'confiscated_document_type', 'confiscated_document_name',
                   'confiscated_document_number'}
IMPORT_FIELDS = {'vehicle_brand', 'vehicle_model', 'remarks'}
WALK_IN_FIELDS = DOCUMENT_FIELDS | IMPORT_FIELDS | {
    'violator_name', 'license_number', 'plate_number', 'registration_number', 'vehicle_use',
    'vehicle_type', 'address', 'location', 'date_issued', 'violation_type_ids',
}


def owned_ticket(pk, actor):
    try:
        v = Violation.objects.select_for_update().get(pk=pk)
    except Violation.DoesNotExist:
        raise NotFound('Assessment unavailable.')
    require_actionable(v)
    if v.status != Violation.Status.PROCESSING or v.locked_by_id != actor.pk:
        raise PaymentConflict('Reopen this assessment from the queue.')
    return v


def previous(actor, request_id):
    return PreparationRequest.objects.filter(actor=actor, request_id=request_id).first()


class PrepareAssessment(StaffEndpoint):
    @transaction.atomic
    def get(self, request, request_id):
        actor = _actor(request.user)
        prior = previous(actor, request_id)
        if not prior:
            raise NotFound('Preparation not found.')
        v = owned_ticket(prior.original_violation_id, actor)
        return Response({'id': v.pk})

    @transaction.atomic
    def post(self, request, request_id):
        actor = _actor(request.user)
        data = Preparation(data=request.data)
        data.is_valid(raise_exception=True)
        payload = data.validated_data
        fields = payload['fields']
        digest = _digest(request.data)
        prior = previous(actor, request_id)
        if prior:
            if prior.request_hash != digest:
                raise PaymentConflict('Preparation key already used. Reload the assessment.')
            v = owned_ticket(prior.original_violation_id, actor)
            if v.updated_at != prior.version:
                raise PaymentConflict()
            return Response(ViolationDetailSerializer(v, context={'request': request}).data)

        pk = payload.get('violation_id')
        v = owned_ticket(pk, actor) if pk else None
        if v and (payload.get('expected_updated_at') != v.updated_at or _current(v)):
            raise PaymentConflict('Reload the assessment and check the current slip.')
        allowed = WALK_IN_FIELDS
        if v and v.source == Violation.Source.ENFORCER_OVR:
            allowed = set(DOCUMENT_FIELDS)
            if not v.license_number:
                allowed.add('license_number')
            if fields.get('license_status', v.license_status) != v.license_status:
                raise PaymentConflict('The original confiscation status is locked.')
        elif v and v.source == Violation.Source.IMPORTED:
            allowed = IMPORT_FIELDS
        if fields.keys() - allowed or ('violation_type_ids' in fields and not fields['violation_type_ids']):
            raise serializers.ValidationError('Invalid preparation fields.')
        if not v:
            fields = dict(fields, source=Violation.Source.STAFF_WALK_IN, ovr_number='',
                          status=Violation.Status.PROCESSING)
        serializer = ViolationDetailSerializer(v, data=fields, partial=bool(v), context={'request': request})
        serializer.is_valid(raise_exception=True)
        v = serializer.save() if v else serializer.save(enforcer=None, locked_by=actor)
        if not v.assessed_by_id and not getattr(getattr(v, 'assessment', None), 'assessed_by_id', None):
            record_assessor(v, actor)
        v.refresh_from_db()
        PreparationRequest.objects.create(actor=actor, request_id=request_id, request_hash=digest,
                                          original_violation_id=v.pk, version=v.updated_at)
        log_action(user=actor, request=request, action='UPDATE' if pk else 'CREATE',
                   module='Assessment Preparation', description='Prepared assessment for acknowledgment',
                   target_type='Violation', target_id=v.pk,
                   details={'request_id': str(request_id), 'digest': digest, 'version': v.updated_at.isoformat()})
        return Response(ViolationDetailSerializer(v, context={'request': request}).data)
