from django.urls import path
from . import views

urlpatterns = [
    path('pemeliharaan/lapor-kerusakan/', views.damage_report_view, name='damage_report'),
    path('pemeliharaan/status-perbaikan/', views.repair_status_view, name='repair_status'),
    path('pemeliharaan/status-perbaikan/export/', views.repair_status_export_view, name='repair_status_export'),
    path('pemeliharaan/lapor-perbaikan/', views.repair_status_view, name='report_repair'),
    path('api/damage-reports/complete/', views.CompleteDamageReportAPIView.as_view(), name='api_complete_damage_general'),
    path('api/damage-reports/<int:pk>/complete/', views.CompleteDamageReportAPIView.as_view(), name='api_complete_damage'),
    path('api/damage-reports/<int:pk>/status/', views.DamageReportStatusUpdateAPIView.as_view(), name='api_update_damage_status'),
    path('api/damage-reports/status/', views.DamageReportStatusUpdateAPIView.as_view(), name='api_update_damage_status_general'),
    path('api/damage-reports/delete/', views.DamageReportDeleteAPIView.as_view(), name='api_delete_damages'),
    path('api/damage-reports/<int:pk>/delete/', views.DamageReportDeleteAPIView.as_view(), name='api_delete_damage'),
]
