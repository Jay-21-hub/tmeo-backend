"""Feature-gated staff endpoints. Never mutate a final ticket."""
from django.conf import settings
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdminOrStaff
from .acknowledgments import (
    PRINT_RESULTS, access_document, document_data, generate_acknowledgment,
)


class Generation(serializers.Serializer):
    request_id = serializers.UUIDField()
    expected_updated_at = serializers.DateTimeField()
    expected_revision = serializers.IntegerField(min_value=0, required=False)
    or_number = serializers.CharField(max_length=50)
    received_by_personnel = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    amount_received = serializers.DecimalField(max_digits=10, decimal_places=2, required=False)


class Revision(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1)


class PrintEvent(Revision):
    attempt_id = serializers.UUIDField()
    event = serializers.ChoiceField(choices=['requested', *PRINT_RESULTS])


class PaymentWorkflow(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrStaff]

    def get(self, request):
        return Response({'acknowledgments_required': settings.PAYMENT_ACKNOWLEDGMENTS_ENABLED},
                        headers={'Cache-Control': 'private, no-store'})


class StaffEndpoint(APIView):
    permission_classes = [IsAuthenticated, IsAdminOrStaff]

    def initial(self, request, *args, **kwargs):
        if not settings.PAYMENT_ACKNOWLEDGMENTS_ENABLED or kwargs.get('pk', 0) > 2**63 - 1:
            raise NotFound()
        super().initial(request, *args, **kwargs)

    def finalize_response(self, *args, **kwargs):
        response = super().finalize_response(*args, **kwargs)
        response['Cache-Control'] = 'private, no-store'
        return response


class DocumentView(StaffEndpoint):
    def get(self, request, pk, reference=None):
        return Response(access_document(request=request, violation_id=pk, reference=reference))


class AcknowledgmentView(DocumentView):
    def post(self, request, pk):
        data = Generation(data=request.data)
        data.is_valid(raise_exception=True)
        doc = generate_acknowledgment(actor=request.user, violation_id=pk, request=request,
                                      **data.validated_data)
        return Response(document_data(doc))


class PrintEventView(StaffEndpoint):
    def post(self, request, pk, reference):
        data = PrintEvent(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(access_document(request=request, violation_id=pk, reference=reference,
                                        **data.validated_data))


class InvalidateView(StaffEndpoint):
    def post(self, request, pk, reference):
        data = Revision(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(access_document(request=request, violation_id=pk, reference=reference,
                                        event='invalidate', **data.validated_data))
