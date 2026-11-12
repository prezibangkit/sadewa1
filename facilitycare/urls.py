from django.urls import path
from . import views

urlpatterns = [
    path('pemeliharaan/perawatan-fasilitas/', views.facilitycare_view, name='facility_care'),
    path('pemeliharaan/perawatan-fasilitas/<int:pk>/pdf/', views.facility_care_pdf_view, name='facility_care_pdf'),
    path('pemeliharaan/perawatan-fasilitas/<int:pk>/delete/', views.facility_care_delete_view, name='facility_care_delete'),
    path('pemeliharaan/perawatan-fasilitas/<int:pk>/toggle-kanit-ttd/', views.facility_care_toggle_kanit_view, name='facility_care_toggle_kanit'),
]
