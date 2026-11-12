from django.contrib import admin
from .models import RoomTariff, InvoiceMeta, InvoiceDocument, InvoiceSetting


@admin.register(RoomTariff)
class RoomTariffAdmin(admin.ModelAdmin):
    list_display = ('effective_from', 'executive', 'standard', 'extra_bed', 'is_active')
    list_filter = ('is_active',)


@admin.register(InvoiceMeta)
class InvoiceMetaAdmin(admin.ModelAdmin):
    list_display = ('invoice_number', 'reservation', 'night_count', 'extra_bed_count', 'subtotal', 'admin_fee', 'deposit', 'total_due', 'paid_status', 'paid_at')
    list_filter = ('paid_status', 'deleted_at')
    search_fields = ('invoice_number', 'reservation__guest_name', 'reservation__code')


@admin.register(InvoiceDocument)
class InvoiceDocumentAdmin(admin.ModelAdmin):
    list_display = ('invoice_meta', 'file', 'generated_by', 'created_at')


@admin.register(InvoiceSetting)
class InvoiceSettingAdmin(admin.ModelAdmin):
    list_display = ('bank_name', 'bank_account_number', 'bank_account_name', 'sign_title', 'sign_name', 'sign_nip', 'show_setting_button', 'updated_at')
    list_filter = ('show_setting_button', 'show_signature')
