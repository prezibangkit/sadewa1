from django.urls import path
from . import views

urlpatterns = [
    path('kehadiran/petugas-hari-ini/', views.today_officers_view, name='today_officers'),
    path('kehadiran/presensi/', views.attendance_view, name='attendance'),
    path('kehadiran/rekap/', views.attendance_recap_view, name='attendance_recap'),
    path('kehadiran/rekap/export/', views.attendance_export_view, name='attendance_recap_export'),
    path('kehadiran/rekap/delete/', views.attendance_bulk_delete_view, name='attendance_recap_delete'),
]
