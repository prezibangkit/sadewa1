from django.urls import path
from . import views

urlpatterns = [
    path('kehadiran/petugas-hari-ini/', views.today_officers_view, name='today_officers'),
    path('kehadiran/jadwal-piket/', views.duty_schedule_view, name='duty_schedule'),
    path('kehadiran/jadwal-piket/update-cell/', views.duty_schedule_update_cell_view, name='duty_schedule_update_cell'),
    path('kehadiran/jadwal-piket/export/', views.duty_schedule_export_view, name='duty_schedule_export'),
    path('kehadiran/presensi/', views.attendance_view, name='attendance'),
    path('kehadiran/rekap/', views.attendance_recap_view, name='attendance_recap'),
    path('kehadiran/rekap/export/', views.attendance_export_view, name='attendance_recap_export'),
    path('kehadiran/rekap/delete/', views.attendance_bulk_delete_view, name='attendance_recap_delete'),
    path('kehadiran/rekap/recall-drive/catalog/', views.attendance_drive_catalog_api, name='attendance_recap_drive_catalog'),
    path('kehadiran/rekap/recall-drive/preview/', views.attendance_drive_preview_api, name='attendance_recap_drive_preview'),
    path('kehadiran/rekap/recall-drive/execute/', views.attendance_drive_recall_execute_api, name='attendance_recap_drive_execute'),
]
