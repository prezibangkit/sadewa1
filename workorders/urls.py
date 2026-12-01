from django.urls import path
from . import views

urlpatterns = [
    path('pemeliharaan/lembar-kerja/', views.workorders_view, name='workorders'),
    path('pemeliharaan/lapor-pa/<int:pk>/pdf/', views.lapor_pa_pdf_download_view, name='lapor_pa_pdf'),
    path('pemeliharaan/lapor-pa/<int:pk>/toggle-kanit-ttd/', views.toggle_kanit_signature_view, name='toggle_kanit_signature'),
    # Manajemen Kegiatan & Operasional Harian Asrama (Khusus Admin)
    path('pemeliharaan/lapor-pa/kegiatan/tambah/', views.lapor_pa_item_create_view, name='lapor_pa_item_create'),
    path('pemeliharaan/lapor-pa/kegiatan/<int:pk>/ubah/', views.lapor_pa_item_update_view, name='lapor_pa_item_update'),
    path('pemeliharaan/lapor-pa/kegiatan/<int:pk>/hapus/', views.lapor_pa_item_delete_view, name='lapor_pa_item_delete'),
    path('pemeliharaan/lapor-pa/kegiatan/<int:pk>/urutan/', views.lapor_pa_item_reorder_view, name='lapor_pa_item_reorder'),
]
