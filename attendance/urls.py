from django.urls import path
from . import views

urlpatterns = [
    path('kehadiran/presensi/', views.attendance_view, name='attendance'),
    path('kehadiran/rekap/', views.attendance_recap_view, name='attendance_recap'),
    path('kehadiran/rekap/export/', views.attendance_export_view, name='attendance_recap_export'),
]
