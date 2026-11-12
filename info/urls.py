from django.urls import path
from . import views

urlpatterns = [
    path('informasi/fasilitas/', views.facilities_view, name='facilities'),
    path('informasi/dokumentasi/', views.documentation_view, name='documentation'),
    path('informasi/dokumen/', views.documents_view, name='documents'),
    path('informasi/inventaris/', views.inventory_rooms_view, name='inventory'),
    path('informasi/inventaris/ruangan/', views.inventory_rooms_view, name='inventory_rooms'),
    path('informasi/inventaris/ruangan/<int:pk>/hapus/', views.inventory_room_delete_view, name='inventory_room_delete'),
    path('informasi/inventaris/rumah-tangga/', views.inventory_household_view, name='inventory_household'),
    path('informasi/inventaris/rumah-tangga/masuk/', views.household_stock_in_view, name='household_stock_in'),
    path('informasi/inventaris/rumah-tangga/keluar/', views.household_stock_out_view, name='household_stock_out'),
    path('informasi/peminjaman-barang/', views.item_loans_view, name='item_loans'),
    path('informasi/peminjaman-barang/<int:pk>/pdf/', views.item_loan_pdf_view, name='item_loan_pdf'),
    path('informasi/peminjaman-barang/rekap-pdf/', views.item_loans_recap_pdf_view, name='item_loans_recap_pdf'),
    path('informasi/serah-terima-barang/', views.item_handovers_view, name='item_handovers'),
    path('informasi/serah-terima-barang/<int:pk>/pdf/', views.item_handover_pdf_view, name='item_handover_pdf'),
    path('informasi/serah-terima-barang/<int:pk>/excel/', views.item_handover_excel_view, name='item_handover_excel'),
    path('informasi/serah-terima-barang/<int:pk>/hapus/', views.item_handover_delete_view, name='item_handover_delete'),
    path('informasi/serah-terima-barang/rekap-pdf/', views.item_handovers_recap_pdf_view, name='item_handovers_recap_pdf'),
    path('informasi/serah-terima-barang/rekap-excel/', views.item_handovers_recap_excel_view, name='item_handovers_recap_excel'),
    path('pinjam-barang/', views.public_item_loan_form_view, name='public_item_loan_form'),
    path('pinjam-barang/cari-pinjaman/', views.public_lookup_loans_api_view, name='public_lookup_loans_api'),
    path('pinjam-barang/<int:pk>/pdf/', views.public_item_loan_pdf_view, name='public_item_loan_pdf'),
    path('informasi/lembur/', views.overtime_view, name='overtime_reports'),
    path('informasi/kebutuhan/', views.need_report_view, name='need_reports'),
]
