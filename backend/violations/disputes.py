"""Authenticated complaint entry and administrative decisions on active tickets."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.utils import log_action
from notifications.models import Notification
from .acknowledgments import PaymentConflict, invalidate_for_dispute
from .models import LicenseCustody, Violation, ViolationDispute
from accounts.permissions import IsAdmin, IsAdminOrStaff


class Complaint(serializers.Serializer):
    complaint_reason = serializers.CharField(max_length=2000)
    remarks = serializers.CharField(max_length=2000, allow_blank=True, default='')


class Resolution(serializers.Serializer):
    decision = serializers.ChoiceField(choices=['upheld', 'declined'])
    resolution_reason = serializers.CharField(max_length=2000)


class DisputeRecord(serializers.ModelSerializer):
    submitted_by_name = serializers.CharField(source='submitted_by.full_name')
    reviewed_by_name = serializers.CharField(source='reviewed_by.full_name', default=None)

    class Meta:
        model = ViolationDispute
        fields = ('id', 'complaint_reason', 'remarks', 'submitted_by_name', 'submitted_at',
                  'status', 'decision', 'resolution_reason', 'reviewed_by_name', 'resolved_at')


def decline_restriction(ticket):
    if ticket.status == 'paid':
        return 'Payment is complete. Declining requires a separate authorized payment review.'
    if ticket.license_status in ('confiscated', 'other_documents') or LicenseCustody.objects.filter(
            violation=ticket).exclude(status='released').exists():
        return 'Resolve confiscated document custody separately before declining. No document will be released.'
    return ''


def record_transition(case, before, request):
    ticket = case.violation
    # Expire forms prepared before the transition. Keep assessment, owner and payment state.
    if ticket.status != 'paid':
        Violation.objects.filter(pk=ticket.pk).update(updated_at=timezone.now())
    state = case.decision or 'open'
    when = case.resolved_at or case.submitted_at
    title = {'open': 'Complaint recorded', 'upheld': 'Violation upheld', 'declined': 'Violation declined'}[state]
    log_action(user=request.user, request=request, action='UPDATE' if case.decision else 'CREATE',
               module='Violation Disputes', target_type='ViolationDispute', target_id=case.pk,
               description=f'{title} for violation #{ticket.pk}',
               changes={'dispute_state': {'before': before, 'after': state}},
               details={'violation_id': ticket.pk, 'dispute_id': case.pk, 'timestamp': when.isoformat(),
                        'before': before, 'after': state})
    for role in ('admin', 'staff'):
        Notification.objects.create(
            recipient_role=role, notif_type=Notification.Type.VIOLATION_DISPUTE,
            title=title, message=f'{title} for violation #{ticket.pk}.',
            related_user=request.user, related_violation_id=str(ticket.pk))


class Disputes(APIView):
    permission_classes = [IsAdminOrStaff]

    def get(self, request, pk):
        ticket = get_object_or_404(Violation, pk=pk)
        history = ticket.disputes.select_related('submitted_by', 'reviewed_by')
        return Response({
            'ticket': {
                'id': ticket.pk, 'ovr_number': ticket.ovr_number, 'name': ticket.violator_name,
                'status': ticket.status, 'date_issued': ticket.date_issued, 'location': ticket.location,
                'plate_number': ticket.plate_number, 'penalty': ticket.penalty_amount,
                'enforcer': ticket.enforcer_name_snapshot or (ticket.enforcer.full_name if ticket.enforcer_id else ''),
                'items': list(ticket.items.values_list('violation_type__name', flat=True)),
            },
            'evidence': [{'id': photo.pk, 'url': request.build_absolute_uri(photo.image.url),
                          'captured_at': photo.captured_at} for photo in ticket.evidence.all() if photo.image],
            'history': DisputeRecord(history, many=True).data,
            'decline_restriction': decline_restriction(ticket),
        }, headers={'Cache-Control': 'no-store'})

    @transaction.atomic
    def post(self, request, pk):
        form = Complaint(data=request.data)
        form.is_valid(raise_exception=True)
        # Same lock as assessment, settlement, physical receiving and archive.
        ticket = get_object_or_404(Violation.objects.select_for_update(), pk=pk)
        previous = ticket.disputes.first()
        if previous and previous.status == 'open':
            raise PaymentConflict('This violation already has an open complaint.')
        if previous and previous.decision == 'declined':
            raise PaymentConflict('This violation has already been declined.')
        if ticket.status != 'paid':
            invalidate_for_dispute(ticket, request.user, request)
        case = ViolationDispute.objects.create(violation=ticket, submitted_by=request.user,
                                               **form.validated_data)
        record_transition(case, previous.decision if previous else 'none', request)
        return Response({'id': case.pk, 'state': 'open'}, status=201)


class ResolveDispute(APIView):
    permission_classes = [IsAdmin]

    @transaction.atomic
    def post(self, request, pk, dispute_id):
        form = Resolution(data=request.data)
        form.is_valid(raise_exception=True)
        ticket = get_object_or_404(Violation.objects.select_for_update(), pk=pk)
        case = get_object_or_404(ViolationDispute.objects.select_for_update(), violation=ticket, pk=dispute_id)
        if case.status != 'open':
            raise PaymentConflict('This complaint has already been resolved.')
        if form.validated_data['decision'] == 'declined':
            restriction = decline_restriction(ticket)
            if restriction:
                raise PaymentConflict(restriction)
        case.status = 'resolved'
        case.decision = form.validated_data['decision']
        case.resolution_reason = form.validated_data['resolution_reason']
        case.reviewed_by = request.user
        case.resolved_at = timezone.now()
        case.save(update_fields=['status', 'decision', 'resolution_reason', 'reviewed_by', 'resolved_at'])
        record_transition(case, 'open', request)
        return Response({'id': case.pk, 'state': case.decision})
