from django.urls import path
from . import views

urlpatterns = [
    path('pemeliharaan/lembar-kerja/', views.workorders_view, name='workorders'),
    path('pemeliharaan/lapor-pa/<int:pk>/pdf/', views.lapor_pa_pdf_download_view, name='lapor_pa_pdf'),
    path('pemeliharaan/lapor-pa/<int:pk>/toggle-kanit-ttd/', views.toggle_kanit_signature_view, name='toggle_kanit_signature'),
]
