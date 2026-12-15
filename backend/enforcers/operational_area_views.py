from django.db import transaction, IntegrityError
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdmin
from audit.utils import build_changes, log_action, snapshot

from .models import OperationalArea
from .operational_area_serializers import OperationalAreaSerializer, OperationalAreaWriteSerializer

AUDIT_FIELDS = ('name', 'description', 'latitude', 'longitude', 'radius_meters', 'is_active')
MODULE = 'Operational Areas'


class OperationalAreaListCreateView(generics.ListCreateAPIView):
    """
    GET  /api/enforcers/operational-areas/
         Admin only. ?active=1 limits to active rows (future schedule dropdown).
         ?search=<text> filters by name (case-insensitive contains).
    POST /api/enforcers/operational-areas/  — Admin only.
    """
    permission_classes = [IsAdmin]
    pagination_class = None
    serializer_class = OperationalAreaSerializer

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return OperationalAreaWriteSerializer
        return OperationalAreaSerializer

    def get_queryset(self):
        qs = OperationalArea.objects.all()
        if self.request.query_params.get('active') == '1':
            qs = qs.filter(is_active=True)
        search = (self.request.query_params.get('search') or '').strip()
        if search:
            qs = qs.filter(name__icontains=search)
        return qs

    @transaction.atomic
    def perform_create(self, serializer):
        try:
            with transaction.atomic():
                instance = serializer.save(created_by=self.request.user, updated_by=self.request.user)
        except IntegrityError:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'name': 'Operational area conflicts with an existing record.'})
        log_action(
            user=self.request.user,
            action='CREATE',
            module=MODULE,
            description=f'{self.request.user.full_name} created operational area: {instance.name}',
            request=self.request,
            target_type='OperationalArea',
            target_id=instance.id,
            changes=build_changes({}, snapshot(instance, AUDIT_FIELDS)),
        )


class OperationalAreaDetailView(generics.RetrieveUpdateAPIView):
    """GET/PATCH /api/enforcers/operational-areas/<id>/ — Admin only. No DELETE."""
    permission_classes = [IsAdmin]
    queryset = OperationalArea.objects.all()
    http_method_names = ['get', 'patch', 'head', 'options']

    def get_serializer_class(self):
        if self.request.method == 'PATCH':
            return OperationalAreaWriteSerializer
        return OperationalAreaSerializer

    @transaction.atomic
    def patch(self, request, *args, **kwargs):
        return super().patch(request, *args, **kwargs)

    def get_queryset(self):
        qs = super().get_queryset()
        return qs.select_for_update() if self.request.method == 'PATCH' else qs

    def perform_update(self, serializer):
        before = snapshot(serializer.instance, AUDIT_FIELDS)
        try:
            with transaction.atomic():
                instance = serializer.save(updated_by=self.request.user)
        except IntegrityError:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'name': 'Operational area conflicts with an existing record.'})
        log_action(
            user=self.request.user,
            action='UPDATE',
            module=MODULE,
            description=f'{self.request.user.full_name} updated operational area: {instance.name}',
            request=self.request,
            target_type='OperationalArea',
            target_id=instance.id,
            changes=build_changes(before, snapshot(instance, AUDIT_FIELDS)),
        )


class _OperationalAreaStatusView(APIView):
    permission_classes = [IsAdmin]
    target_active = None

    @transaction.atomic
    def post(self, request, pk):
        try:
            area = OperationalArea.objects.select_for_update().get(pk=pk)
        except OperationalArea.DoesNotExist:
            return Response({'error': 'Operational area not found.'}, status=status.HTTP_404_NOT_FOUND)

        if area.is_active == self.target_active:
            state = 'active' if self.target_active else 'inactive'
            return Response(
                {'message': f'Operational area is already {state}.', 'is_active': area.is_active},
                status=status.HTTP_200_OK,
            )

        if self.target_active:
            clash = OperationalArea.objects.filter(
                name__iexact=area.name, is_active=True,
            ).exclude(pk=area.pk).exists()
            if clash:
                return Response(
                    {'name': 'Another active operational area already uses this name.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        before = snapshot(area, AUDIT_FIELDS)
        area.is_active = self.target_active
        area.updated_by = request.user
        try:
            with transaction.atomic():
                area.save(update_fields=['is_active', 'updated_by', 'updated_at'])
        except IntegrityError:
            return Response({'name': 'Another active operational area already uses this name.'}, status=400)
        action = 'UPDATE'
        verb = 'activated' if self.target_active else 'deactivated'
        log_action(
            user=request.user,
            action=action,
            module=MODULE,
            description=f'{request.user.full_name} {verb} operational area: {area.name}',
            request=request,
            target_type='OperationalArea',
            target_id=area.id,
            changes=build_changes(before, snapshot(area, AUDIT_FIELDS)),
            details={'event': verb.upper()},
        )
        return Response(OperationalAreaSerializer(area).data)


class OperationalAreaActivateView(_OperationalAreaStatusView):
    target_active = True


class OperationalAreaDeactivateView(_OperationalAreaStatusView):
    target_active = False