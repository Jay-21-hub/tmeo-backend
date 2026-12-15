"""Read-only, paginated incident history for authorized administrators."""
from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from accounts.permissions import IsAdmin
from .models import AssignedAreaIncident


class IncidentSerializer(serializers.ModelSerializer):
    # Elapsed incident lifecycle, not a proof of continuously being outside.
    elapsed_seconds = serializers.SerializerMethodField()

    class Meta:
        model = AssignedAreaIncident
        fields = ('id', 'enforcer', 'schedule_reference', 'schedule_date',
                  'enforcer_name', 'enforcer_id_number', 'boundary_name',
                  'boundary_lat', 'boundary_lng', 'boundary_radius_m', 'category',
                  'reason', 'opened_at', 'last_observed_at', 'closed_at', 'close_reason',
                  'elapsed_seconds')
        read_only_fields = fields

    def get_elapsed_seconds(self, obj):
        from django.utils import timezone
        return max(0, int(((obj.closed_at or timezone.now()) - obj.opened_at).total_seconds()))


class IncidentPagination(PageNumberPagination):
    page_size = 50
    max_page_size = 100
    page_size_query_param = 'page_size'


class AssignedAreaIncidentListView(ListAPIView):
    permission_classes = [IsAdmin]
    serializer_class = IncidentSerializer
    pagination_class = IncidentPagination

    def get_queryset(self):
        qs = AssignedAreaIncident.objects.all()
        params = self.request.query_params
        if 'enforcer' in params:
            try:
                pk = int(params['enforcer'])
                if pk < 1 or pk > 9223372036854775807:
                    raise ValueError
            except (ValueError, TypeError):
                raise ValidationError({'enforcer': 'Expected a positive numeric ID.'})
            qs = qs.filter(enforcer_id=pk)
        if 'category' in params:
            if params['category'] not in AssignedAreaIncident.Category.values:
                raise ValidationError({'category': 'Unknown incident category.'})
            qs = qs.filter(category=params['category'])
        if 'status' in params:
            if params['status'] not in ('open', 'closed'):
                raise ValidationError({'status': 'Expected open or closed.'})
            qs = qs.filter(closed_at__isnull=params['status'] == 'open')
        return qs.order_by('-opened_at', '-pk')
