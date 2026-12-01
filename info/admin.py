from django.contrib import admin
from .models import (
    Facility, Documentation, Document, InventoryItem, RoomItemType, OvertimeReport, NeedReport,
    HouseholdItem, HouseholdStockIn, HouseholdStockOut, ItemLoan, ItemHandover,
    NotaDinasSetting, NotaDinas
)


@admin.register(RoomItemType)
class RoomItemTypeAdmin(admin.ModelAdmin):
    list_display = ('name', 'default_condition', 'is_active', 'order')
    list_filter = ('is_active', 'default_condition')
    search_fields = ('name',)
    ordering = ('order', 'name')


@admin.register(Facility)
class FacilityAdmin(admin.ModelAdmin):
    list_display = ('name', 'order')
    ordering = ('order', 'name')


@admin.register(Documentation)
class DocumentationAdmin(admin.ModelAdmin):
    list_display = ('title', 'order')
    ordering = ('order', '-id')


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ('title', 'category', 'uploaded_at')
    list_filter = ('category',)


@admin.register(InventoryItem)
class InventoryItemAdmin(admin.ModelAdmin):
    list_display = ('item_name', 'room', 'quantity', 'condition_percentage', 'condition')
    list_filter = ('condition',)
    search_fields = ('item_name',)


@admin.register(HouseholdItem)
class HouseholdItemAdmin(admin.ModelAdmin):
    list_display = ('name', 'category', 'unit', 'current_stock', 'min_stock', 'stock_status')
    list_filter = ('category',)
    search_fields = ('name',)


@admin.register(HouseholdStockIn)
class HouseholdStockInAdmin(admin.ModelAdmin):
    list_display = ('item', 'quantity', 'date', 'source_origin', 'recorded_by')
    list_filter = ('date', 'item')
    search_fields = ('item__name', 'source_origin')


@admin.register(HouseholdStockOut)
class HouseholdStockOutAdmin(admin.ModelAdmin):
    list_display = ('item', 'quantity', 'date', 'recipient_name', 'allocation', 'recorded_by')
    list_filter = ('date', 'item')
    search_fields = ('item__name', 'recipient_name', 'allocation')


@admin.register(OvertimeReport)
class OvertimeReportAdmin(admin.ModelAdmin):
    list_display = ('officer', 'date', 'hours', 'status')
    list_filter = ('status', 'date')


@admin.register(NeedReport)
class NeedReportAdmin(admin.ModelAdmin):
    list_display = ('officer', 'item_name', 'quantity', 'urgency')
    list_filter = ('urgency',)


@admin.register(ItemLoan)
class ItemLoanAdmin(admin.ModelAdmin):
    list_display = ('item_name', 'quantity', 'serial_number', 'borrower_name', 'nik', 'work_unit', 'borrow_date', 'return_date', 'status')
    list_filter = ('status', 'borrow_date', 'return_date')
    search_fields = ('item_name', 'serial_number', 'borrower_name', 'nik', 'work_unit', 'phone_wa')


@admin.register(NotaDinasSetting)
class NotaDinasSettingAdmin(admin.ModelAdmin):
    list_display = ('id', 'number_pattern', 'default_head_name', 'updated_at')


@admin.register(NotaDinas)
class NotaDinasAdmin(admin.ModelAdmin):
    list_display = ('nomor_surat', 'letter_date', 'perihal', 'kepada', 'source_module', 'created_by', 'updated_at')
    list_filter = ('source_module', 'letter_date')
    search_fields = ('nomor_surat', 'perihal', 'kepada', 'dari', 'opening_text')
