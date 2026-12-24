from django.urls import path

from .views import (
    LeaveTypeDetailView,
    LeaveTypesView,
    MyLeaveDetailView,
    MyLeaveView,
    ReviewLeaveView,
    TeamLeaveView,
)

urlpatterns = [
    path('types/', LeaveTypesView.as_view(), name='leave-types'),
    path('types/<int:type_id>/', LeaveTypeDetailView.as_view(), name='leave-type-detail'),
    path('me/', MyLeaveView.as_view(), name='leave-me'),
    path('me/<int:request_id>/', MyLeaveDetailView.as_view(), name='leave-me-detail'),
    path('team/', TeamLeaveView.as_view(), name='leave-team'),
    path('team/<int:request_id>/review/', ReviewLeaveView.as_view(), name='leave-review'),
]
