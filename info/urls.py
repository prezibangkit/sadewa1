from django.urls import path
from . import views

urlpatterns = [
    path('informasi/fasilitas/', views.facilities_view, name='facilities'),
    path('informasi/dokumentasi/', views.documentation_view, name='documentation'),
    path('informasi/dokumen/', views.documents_view, name='documents'),
    path('informasi/inventaris/', views.inventory_view, name='inventory'),
    path('informasi/lembur/', views.overtime_view, name='overtime_reports'),
    path('informasi/kebutuhan/', views.need_report_view, name='need_reports'),
]
