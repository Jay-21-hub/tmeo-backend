"""Confiscated Licenses API (Staff = daily operations, Admin = oversight)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.db.models import (
    BooleanField, CharField, Count, DateTimeField, Exists, F, IntegerField, OuterRef, Q, Value, Case, When,
)
from django.db.models.fields.json import KT, KeyTextTransform
from django.db.models.functions import Cast, Coalesce, Concat
from django.utils import timezone
from rest_framework import status as http
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAdmin, IsAdminOrStaff
from audit.models import AuditLog
from database_management.models import ArchivedViolation

from .custody import (
    DL, CustodyError, execute, is_paid, resolve_target, review_record,
)
from .custody_models import LicenseCustody, LicenseCustodyEvent
from .custody_serializers import (
    CorrectSerializer, MarkReadySerializer, ReleaseSerializer, ReceiveSerializer, SearchSerializer,
    VerifyDocumentTypeSerializer, event_payload, release_payload,
)
from .models import Violation

MANILA = ZoneInfo('Asia/Manila')
C = CharField()
COLS = ('c_key', 'c_kind', 'c_ref', 'c_orig', 'c_ticket', 'c_owner', 'c_license', 'c_date',
        'c_status', 'c_doc', 'c_version', 'c_released', 'c_custody', 'c_received', 'c_storage', 'c_payment')


def _archived_payment(field):
    return Case(When(**{field: ArchivedViolation.Settlement.SETTLED}, then=Value('paid')),
                default=Value('unsettled'), output_field=C)


def _char(expr):
    return Cast(expr, C)


def _s1_active():
    """Active qualifying violations, left-joined to their (optional) custody."""
    return (
        Violation.objects
        .filter(Q(license_status='confiscated', confiscated_document_type__in=[DL, ''])
                | Q(custody__isnull=False))
        .annotate(
            c_key=Concat(Value('v'), _char('id'), output_field=C),
            c_kind=Value('active', output_field=C),
            c_ref=F('id'), c_orig=F('id'),
            c_ticket=_char('ovr_number'), c_owner=_char('violator_name'),
            c_license=Case(
                When(custody__corrected_license_number__gt='', then=F('custody__corrected_license_number')),
                When(custody__received_license_number__gt='', then=F('custody__received_license_number')),
                default=F('license_number'), output_field=C),
            c_date=F('date_issued'),
            c_status=Coalesce('custody__status', Value('confiscated'), output_field=C),
            c_doc=Coalesce(
                'custody__doc_type_status',
                Case(When(confiscated_document_type='', then=Value('pending')),
                     default=Value('not_required'), output_field=C),
                output_field=C),
            c_version=Coalesce('custody__version', Value(0), output_field=IntegerField()),
            c_released=F('custody__released_at'),
            c_custody=F('custody__id'),
            c_received=F('custody__received_at'),
            c_storage=F('custody__storage_reference'), c_payment=F('status'),
        )
    )


def _s2_archived_custody():
    """Custody rows linked to an archived violation: the row itself qualifies."""
    return (
        LicenseCustody.objects.filter(archived_violation__isnull=False)
        .annotate(
            c_key=Concat(Value('a'), _char('archived_violation_id'), output_field=C),
            c_kind=Value('archived', output_field=C),
            c_ref=F('archived_violation_id'), c_orig=F('original_violation_id'),
            c_ticket=Coalesce(_char(KeyTextTransform('ovr_number', 'archived_violation__data')), Value(''), output_field=C),
            c_owner=_char('archived_violation__violator_name'),
            c_license=Case(
                When(corrected_license_number__gt='', then=F('corrected_license_number')),
                When(received_license_number__gt='', then=F('received_license_number')),
                default=F('archived_violation__license_number'), output_field=C),
            c_date=F('archived_violation__date_issued'),
            c_status=_char('status'), c_doc=_char('doc_type_status'),
            c_version=F('version'), c_released=F('released_at'), c_custody=F('id'),
            c_received=F('received_at'),
            c_storage=F('storage_reference'), c_payment=_archived_payment('archived_violation__settlement_status'),
        )
    )


def _s3_archived_snapshots():
    """Archived snapshots that qualify from their JSON and have no custody row
    and no active violation with the same id + date_issued."""
    active_twin = Violation.objects.filter(
        id=OuterRef('original_violation_id'), date_issued=OuterRef('date_issued'))
    return (
        ArchivedViolation.objects
        .filter(data__license_status='Confiscated')
        .filter(Q(data__confiscated_document_type__in=[DL, '']) | ~Q(data__has_key='confiscated_document_type'))
        .filter(custody__isnull=True)
        .exclude(Exists(active_twin))
        .annotate(
            c_typ=Coalesce(_char(KT('data__confiscated_document_type')), Value(''), output_field=C),
            c_key=Concat(Value('a'), _char('id'), output_field=C),
            c_kind=Value('archived', output_field=C),
            c_ref=F('id'), c_orig=F('original_violation_id'),
            c_ticket=Coalesce(_char(KT('data__ovr_number')), Value(''), output_field=C),
            c_owner=_char('violator_name'), c_license=_char('license_number'),
            c_date=F('date_issued'),
            c_status=Value('confiscated', output_field=C),
            c_doc=Case(When(c_typ='', then=Value('pending')),
                       default=Value('not_required'), output_field=C),
            c_version=Value(0, output_field=IntegerField()),
            c_released=Value(None, output_field=DateTimeField()),
            c_custody=Value(None, output_field=IntegerField()),
            c_received=Value(None, output_field=DateTimeField()),
            c_storage=Value('', output_field=C), c_payment=_archived_payment('settlement_status'),
        )
    )


def _parse_day(s, end=False):
    try:
        d = datetime.strptime(s, '%Y-%m-%d')
    except (TypeError, ValueError):
        return None
    d = d.replace(tzinfo=MANILA)
    return d + timedelta(days=1) if end else d


def _filtered(qs, p, is_admin):
    q = (p.get('search') or '').strip()
    if q:
        match = Q(c_ticket__icontains=q) | Q(c_owner__icontains=q) | Q(c_license__icontains=q)
        match |= Q(c_storage__icontains=q) | Q(c_key__iexact=q)
        if q.upper().startswith('LC-') and q[3:].isascii() and q[3:].isdigit() and len(q) <= 21:
            match |= Q(c_custody=int(q[3:]))
        qs = qs.filter(match)
    st = p.get('status')
    if st in ('confiscated', 'ready_for_release', 'released'):
        qs = qs.filter(c_status=st)
    elif st in ('held', 'reported'):
        qs = qs.filter(c_status='confiscated', c_received__isnull=st == 'reported')
    # Exact predicates matching the Admin overview's six counters.
    metric = p.get('metric') if is_admin else None
    if metric in ('receipts', 'current', 'ready', 'released', 'reported', 'legacy'):
        qs = qs.exclude(c_doc='excluded')
        if metric in ('receipts', 'current', 'ready', 'released'):
            qs = qs.filter(c_received__isnull=False)
        if metric == 'current':
            qs = qs.exclude(c_status='released')
        elif metric == 'ready':
            qs = qs.filter(c_status='ready_for_release')
        elif metric == 'released':
            qs = qs.filter(c_status='released')
        elif metric == 'reported':
            qs = qs.filter(c_status='confiscated', c_received__isnull=True)
        elif metric == 'legacy':
            qs = qs.filter(Q(c_received__isnull=True) | Q(c_doc='pending'))
    if p.get('scope') == 'release':
        qs = qs.exclude(c_status='released').exclude(c_doc='excluded')
    payment = p.get('payment')
    if payment == 'paid':
        qs = qs.filter(c_payment='paid')
    elif payment == 'unpaid':
        qs = qs.exclude(c_payment='paid')
    received_from = _parse_day(p.get('received_from'))
    received_to = _parse_day(p.get('received_to'), end=True)
    if received_from:
        qs = qs.filter(c_received__gte=received_from)
    if received_to:
        qs = qs.filter(c_received__lt=received_to)
    start, end = _parse_day(p.get('date_from')), _parse_day(p.get('date_to'), end=True)
    if start:
        qs = qs.filter(c_date__gte=start)
    if end:
        qs = qs.filter(c_date__lt=end)
    legacy = p.get('legacy')
    if legacy == 'only':
        qs = qs.exclude(c_doc='not_required')
    elif legacy == 'exclude':
        qs = qs.filter(c_doc='not_required')
    if not (is_admin and p.get('include_excluded') in ('1', 'true', 'True')):
        qs = qs.exclude(c_doc='excluded')
    return qs.order_by()


def build_union(params, is_admin, *, grouped=False):
    # The three sources are disjoint. Aggregate before combining so a page
    # never materializes the full ledger or its personal data in Python.
    parts = []
    for source in (_s1_active, _s2_archived_custody, _s3_archived_snapshots):
        qs = _filtered(source(), params, is_admin)
        if grouped:
            qs = qs.annotate(physical=Case(When(c_received__isnull=False, then=Value(True)),
                                           default=Value(False), output_field=BooleanField()))
            parts.append(qs.values('c_status', 'c_doc', 'physical').annotate(n=Count('pk')))
        else:
            parts.append(qs.values(*COLS))
    return parts[0].union(*parts[1:], all=True)


def _row(r, is_admin, now, actors):
    out = {
        'key': r['c_key'], 'record_kind': r['c_kind'], 'ticket_number': r['c_ticket'] or None,
        'owner_name': r['c_owner'], 'license_number': r['c_license'],
        'date_confiscated': r['c_date'], 'status': r['c_status'],
        'doc_type_status': r['c_doc'],
        'document_type_unverified': r['c_doc'] == 'pending',
        'legacy': r['c_doc'] != 'not_required',
        'version': r['c_version'], 'released_at': r['c_released'],
        'received_at': r['c_received'],
        'custody_id': r['c_custody'], 'received_by': actors.get(r['c_custody']),
        'storage_reference': r['c_storage'] or None, 'payment_status': r['c_payment'],
    }
    if is_admin:
        # Neutral elapsed-time display only - no overdue classification.
        end = r['c_released'] or now
        out['days_held'] = max((end - (r['c_received'] or r['c_date'])).days, 0)
    return out


def _summary(params, is_admin):
    s = dict.fromkeys(('total', 'confiscated', 'pending_release', 'released',
                       'legacy_unverified', 'held', 'reported'), 0)
    overview = dict.fromkeys(('receipts', 'current', 'ready', 'released', 'legacy'), 0)
    for r in build_union(params, is_admin, grouped=True):
        st, doc, n = r['c_status'], r['c_doc'], r['n']
        s['total'] += n
        key = {'confiscated': 'confiscated', 'ready_for_release': 'pending_release',
               'released': 'released'}[st]
        s[key] += n
        if st == 'confiscated':
            s['held' if r['physical'] else 'reported'] += n
        if doc == 'pending':
            s['legacy_unverified'] += n
        if doc == 'excluded':
            continue
        if r['physical']:
            overview['receipts'] += n
            overview['released' if st == 'released' else 'current'] += n
            if st == 'ready_for_release':
                overview['ready'] += n
        if not r['physical'] or doc == 'pending':
            overview['legacy'] += n
    if is_admin:
        s['overview'] = overview
    return s


class CustodyListView(APIView):
    permission_classes = [IsAdminOrStaff]

    def get(self, request):
        is_admin = request.user.role == 'admin'
        all_rows = build_union(request.query_params, is_admin).order_by('-c_date', 'c_key')
        now = timezone.now()
        summary = _summary(request.query_params, is_admin)
        try:
            size = min(max(int(request.query_params.get('page_size', 10)), 1), 100)
            page = max(int(request.query_params.get('page', 1)), 1)
        except ValueError:
            size, page = 10, 1
        rows = list(all_rows[(page - 1) * size: page * size]) if (page - 1) * size < summary['total'] else []
        actors = dict(LicenseCustodyEvent.objects.filter(
            operation='receive', custody_id__in=[r['c_custody'] for r in rows if r['c_received']],
        ).values_list('custody_id', 'actor_name_snapshot'))
        return Response({
            'count': summary['total'], 'page': page, 'page_size': size,
            'summary': summary,
            'results': [_row(r, is_admin, now, actors) for r in rows],
        })


class CustodySummaryView(APIView):
    permission_classes = [IsAdminOrStaff]

    def get(self, request):
        is_admin = request.user.role == 'admin'
        return Response(_summary(request.query_params, is_admin))


def _error(e):
    body = {'code': e.code, 'detail': e.message, **e.extra}
    return Response(body, status=e.status)


def _detail(target, custody, is_admin):
    v, a = target.violation, target.archived
    if v is not None:
        data = {
            'ticket_number': v.ovr_number or None, 'owner_name': v.violator_name,
            'license_number': v.license_number, 'date_confiscated': v.date_issued,
            'violations': [i.violation_type.name for i in v.items.select_related('violation_type')],
            'notes': v.remarks,
        }
        legacy_blank = (v.confiscated_document_type or '') == ''
    else:
        d = a.data or {}
        data = {
            'ticket_number': d.get('ovr_number') or None, 'owner_name': a.violator_name,
            'license_number': a.license_number, 'date_confiscated': a.date_issued,
            'violations': [i.get('name', '') for i in d.get('items', [])],
            'notes': d.get('remarks', ''),
        }
        legacy_blank = d.get('confiscated_document_type', '') in ('', None)
    if custody:
        data['license_number'] = custody.corrected_license_number or custody.received_license_number or data['license_number']
    data['receipt'] = None
    if custody and custody.received_at:
        event = custody.events.filter(operation='receive').first()
        data['receipt'] = {
            'received_at': custody.received_at,
            'received_by': event.actor_name_snapshot if event else custody.received_by.full_name,
            'storage_reference': custody.storage_reference,
            'remarks': custody.receiving_remarks,
            'license_number': custody.received_license_number,
        }
    doc = custody.doc_type_status if custody else ('pending' if legacy_blank else 'not_required')
    data.update({
        'key': target.key, 'record_kind': target.kind,
        'payment_status': v.status if v else ('paid' if is_paid(target) else 'unsettled'),
        'original_violation_id': target.original_id,
        'status': custody.status if custody else 'confiscated',
        'doc_type_status': doc, 'document_type_unverified': doc == 'pending',
        'legacy': doc != 'not_required',
        'version': custody.version if custody else 0,
        'custody_id': custody.pk if custody else None,
        'ready_marked_at': custody.ready_marked_at if custody else None,
        'ready_marked_by': (custody.ready_marked_by.full_name
                            if custody and custody.ready_marked_by_id else ''),
        'release': release_payload(custody),
        'can_correct': is_admin and target.kind == 'active',
    })
    return data


class CustodyDetailView(APIView):
    permission_classes = [IsAdminOrStaff]

    def get(self, request, key):
        from django.db import transaction
        try:
            with transaction.atomic():
                t = resolve_target(key)
        except CustodyError as e:
            return _error(e)
        return Response(_detail(t, t.custody, request.user.role == 'admin'))


class _WriteView(APIView):
    permission_classes = [IsAdminOrStaff]
    serializer_class = None
    operation = None

    def fields(self, d):
        return {}

    def post(self, request, key):
        s = self.serializer_class(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        try:
            res = execute(request.user, self.operation, key, d['expected_version'],
                          d['client_request_id'], self.fields(d), request=request)
        except CustodyError as e:
            return _error(e)
        body = _detail(res.target, res.custody, request.user.role == 'admin')
        body['replayed'] = res.replayed
        return Response(body, status=http.HTTP_200_OK)


class ReceivingSearchView(APIView):
    permission_classes = [IsAdminOrStaff]

    def get(self, request):
        s = SearchSerializer(data=request.query_params)
        s.is_valid(raise_exception=True)
        q, page = s.validated_data['search'], s.validated_data['page']
        start = (page - 1) * 20
        rows = list(Violation.objects.filter(
            Q(license_number__icontains=q) | Q(ovr_number__icontains=q) | Q(violator_name__icontains=q)
            | Q(custody__corrected_license_number__icontains=q)
            | Q(custody__received_license_number__icontains=q)
        ).annotate(number=Case(
            When(custody__corrected_license_number__gt='', then=F('custody__corrected_license_number')),
            When(custody__received_license_number__gt='', then=F('custody__received_license_number')),
            default=F('license_number'), output_field=C,
        )).order_by('-date_issued', 'pk').values(
            'id', 'ovr_number', 'violator_name', 'number', 'plate_number', 'date_issued',
        )[start:start + 21])
        return Response({'results': rows[:20], 'has_more': len(rows) > 20}, headers={'Cache-Control': 'no-store'})


class ReceivingReviewView(APIView):
    permission_classes = [IsAdminOrStaff]

    def get(self, request, key):
        from django.db import transaction
        try:
            with transaction.atomic():
                target = resolve_target(key, receiving=True)
                if not target.violation:
                    raise CustodyError('archived_locked', 'Only active violations can be received.')
                data = review_record(target)
                data['receiver'] = request.user.full_name
                return Response(data, headers={'Cache-Control': 'no-store'})
        except CustodyError as e:
            return _error(e)


class ReceiveView(_WriteView):
    serializer_class, operation = ReceiveSerializer, 'receive'

    def fields(self, d):
        return {k: value for k, value in d.items() if k not in ('expected_version', 'client_request_id')}


class MarkReadyView(_WriteView):
    serializer_class, operation = MarkReadySerializer, 'mark_ready'


class ReleaseView(_WriteView):
    serializer_class, operation = ReleaseSerializer, 'release'

    def fields(self, d):
        return {k: d[k] for k in ('released_to_name', 'claimant_id_type', 'claimant_id_last4',
                                  'authorization_reference', 'release_remarks', 'physical_confirmation')}


class VerifyDocumentTypeView(_WriteView):
    serializer_class, operation = VerifyDocumentTypeSerializer, 'verify_document_type'

    def fields(self, d):
        return {'decision': d['decision'], 'reason': d['reason']}


class CorrectView(_WriteView):
    permission_classes = [IsAdmin]          # corrections are Administrator-only
    serializer_class, operation = CorrectSerializer, 'correct'

    def fields(self, d):
        return {'license_number': d['license_number'], 'reason': d['reason']}


class CustodyTimelineView(APIView):
    """Per-record events. Staff see limited fields; Admin sees everything."""
    permission_classes = [IsAdminOrStaff]

    def get(self, request, key):
        from django.db import transaction
        try:
            with transaction.atomic():
                t = resolve_target(key)
        except CustodyError as e:
            return _error(e)
        is_admin = request.user.role == 'admin'
        events = (LicenseCustodyEvent.objects.filter(custody=t.custody)
                  if t.custody else LicenseCustodyEvent.objects.none())
        return Response({'results': [event_payload(e, is_admin) for e in events]})


class CustodyHistoryView(APIView):
    """Admin-only: global custody history + the matching AuditLog entries."""
    permission_classes = [IsAdmin]

    def get(self, request):
        p = request.query_params
        events = LicenseCustodyEvent.objects.select_related(
            'custody__violation', 'custody__archived_violation').order_by('-created_at', '-id')
        search = (p.get('search') or '').strip()[:150]
        if search:
            match = (Q(custody__violation__ovr_number__icontains=search)
                | Q(custody__violation__violator_name__icontains=search)
                | Q(custody__violation__license_number__icontains=search)
                | Q(custody__archived_violation__data__ovr_number__icontains=search)
                | Q(custody__archived_violation__violator_name__icontains=search)
                | Q(custody__archived_violation__license_number__icontains=search)
                | Q(custody__received_license_number__icontains=search)
                | Q(custody__corrected_license_number__icontains=search))
            if search.upper().startswith('LC-') and search[3:].isascii() and search[3:].isdigit() and len(search[3:]) <= 18:
                match |= Q(custody_id=int(search[3:]))
            events = events.filter(match)
        if p.get('operation'):
            events = events.filter(operation=p['operation'])
        if p.get('personnel'):
            events = events.filter(actor_name_snapshot__icontains=p['personnel'][:150])
        start, end = _parse_day(p.get('date_from')), _parse_day(p.get('date_to'), end=True)
        if start:
            events = events.filter(created_at__gte=start)
        if end:
            events = events.filter(created_at__lt=end)
        try:
            size = min(max(int(p.get('page_size', 50)), 1), 100)
            page = min(max(int(p.get('page', 1)), 1), 1000000)
        except ValueError:
            size, page = 50, 1
        count = events.count()
        rows = []
        for e in events[(page - 1) * size:page * size]:
            c = e.custody
            v, a = c.violation, c.archived_violation
            rows.append({**event_payload(e, True),
                'key': f'v{c.violation_id}' if c.violation_id else f'a{c.archived_violation_id}',
                # Context is current, not a reconstructed historical identity snapshot.
                'current_owner_name': v.violator_name if v else a.violator_name if a else '',
                'current_ticket_number': v.ovr_number if v else (a.data or {}).get('ovr_number') if a else '',
                'current_license_number': c.corrected_license_number or c.received_license_number
                    or (v.license_number if v else a.license_number if a else ''),
            })
        audit = (AuditLog.objects.filter(target_type='LicenseCustody')
                 .order_by('-timestamp').values('id', 'timestamp', 'description', 'target_id', 'status')[:200])
        return Response({'events': rows, 'count': count, 'page': page, 'page_size': size,
                         'audit_log': list(audit)}, headers={'Cache-Control': 'no-store'})
