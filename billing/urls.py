from django.urls import path
from . import views

urlpatterns = [
    path('keuangan/invoice/', views.invoice_list_view, name='invoices'),
    path('keuangan/invoice/<int:pk>/cetak/', views.invoice_detail_print_view, name='invoice_print'),
    path('keuangan/rekap-sewa/', views.rent_recap_view, name='rent_recap'),
    path('keuangan/rekap-sewa/export/', views.rent_recap_export_view, name='rent_recap_export'),
    # APIs
    path('api/tariffs/', views.TariffAPIView.as_view(), name='api_tariffs'),
    path('api/invoices/<int:pk>/meta/', views.InvoiceMetaAPIView.as_view(), name='api_invoice_meta'),
    path('api/invoices/settings/', views.InvoiceSettingAPIView.as_view(), name='api_invoice_settings'),
    path('api/invoices/settings/toggle-button/', views.ToggleInvoiceSettingButtonAPIView.as_view(), name='api_invoice_settings_toggle_button'),
]
