from django.urls import path
from . import views

urlpatterns = [
    path('', views.dashboard_view, name='dashboard'),
    path('kamar/mapping/', views.room_mapping_view, name='mapping_room'),
    path('kamar/riwayat/', views.room_history_view, name='room_history'),
    # APIs
    path('api/rooms/summary/', views.RoomOccupancySummaryAPIView.as_view(), name='api_rooms_summary'),
    path('api/rooms/create/', views.RoomCreateAPIView.as_view(), name='api_room_create'),
    path('api/rooms/<int:pk>/delete/', views.RoomDeleteAPIView.as_view(), name='api_room_delete'),
    path('api/rooms/<int:room_id>/beds/create/', views.BedCreateAPIView.as_view(), name='api_bed_create'),
    path('api/rooms/beds/<int:pk>/delete/', views.BedDeleteAPIView.as_view(), name='api_bed_delete'),
    path('api/rooms/<int:pk>/status/', views.RoomStatusFastUpdateAPIView.as_view(), name='api_room_status_fast'),
    path('api/rooms/occupants/transfer/', views.OccupantTransferAPIView.as_view(), name='api_occupant_transfer'),
    path('api/rooms/beds/<int:pk>/occupant/', views.BedOccupantUpdateAPIView.as_view(), name='api_bed_occupant_update'),
    path('api/buildings/<int:pk>/visibility/', views.BuildingVisibilityAPIView.as_view(), name='api_building_visibility'),
    path('api/buildings/<int:pk>/delete/', views.BuildingDeleteAPIView.as_view(), name='api_building_delete'),
]
