from django.urls import path
from . import views

urlpatterns = [
    path('pemeliharaan/lapor-kerusakan/', views.damage_report_view, name='damage_report'),
    path('pemeliharaan/status-perbaikan/', views.repair_status_view, name='repair_status'),
    path('api/damage-reports/<int:pk>/complete/', views.CompleteDamageReportAPIView.as_view(), name='api_complete_damage'),
]
