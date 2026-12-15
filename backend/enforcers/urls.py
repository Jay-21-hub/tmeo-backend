from django.urls import path
from . import views
from .incident_views import AssignedAreaIncidentListView
from .monitoring_views import AssignedAreaMonitoringView
from .operational_area_views import (
    OperationalAreaListCreateView,
    OperationalAreaDetailView,
    OperationalAreaActivateView,
    OperationalAreaDeactivateView,
)

urlpatterns = [
    # Enforcer management
    path('',                    views.EnforcerListView.as_view(),    name='enforcer_list'),
    path('deploy/',             views.DeployEnforcerView.as_view(),  name='deploy_enforcer'),

    # GPS Location
    path('live-locations/',     views.LiveLocationsView.as_view(),   name='live_locations'),
    path('assigned-area-incidents/', AssignedAreaIncidentListView.as_view(), name='assigned_area_incidents'),
    path('assigned-area-monitoring/', AssignedAreaMonitoringView.as_view(), name='assigned_area_monitoring'),
    path('update-location/',    views.UpdateLocationView.as_view(),  name='update_location'),

    # Auto duty status
    path('today-status/',       views.TodayDutyStatusView.as_view(), name='today_status'),

    # Schedule — Admin
    path('schedules/',              views.ScheduleListView.as_view(),        name='schedule_list'),
    path('schedules/bulk-assign/',  views.BulkScheduleAssignView.as_view(),  name='schedule_bulk_assign'),
    path('schedules/<int:pk>/',     views.ScheduleDetailView.as_view(),      name='schedule_detail'),

    # Schedule — Enforcer (own schedule)
    path('my-schedule/',        views.MyScheduleView.as_view(),      name='my_schedule'),

    # Operational areas (admin — geofence posts)
    path('operational-areas/',                    OperationalAreaListCreateView.as_view(), name='operational_area_list'),
    path('operational-areas/<int:pk>/',             OperationalAreaDetailView.as_view(),     name='operational_area_detail'),
    path('operational-areas/<int:pk>/activate/',   OperationalAreaActivateView.as_view(),   name='operational_area_activate'),
    path('operational-areas/<int:pk>/deactivate/', OperationalAreaDeactivateView.as_view(), name='operational_area_deactivate'),
]