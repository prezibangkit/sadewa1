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
    path('informasi/lembur/', views.overtime_view, name='overtime_reports'),
    path('informasi/kebutuhan/', views.need_report_view, name='need_reports'),
]
