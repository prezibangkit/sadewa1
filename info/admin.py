from django.contrib import admin
from .models import Facility, Documentation, Document, InventoryItem, OvertimeReport, NeedReport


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
    list_display = ('item_name', 'room', 'quantity', 'condition')
    list_filter = ('condition',)
    search_fields = ('item_name',)


@admin.register(OvertimeReport)
class OvertimeReportAdmin(admin.ModelAdmin):
    list_display = ('officer', 'date', 'hours', 'status')
    list_filter = ('status', 'date')


@admin.register(NeedReport)
class NeedReportAdmin(admin.ModelAdmin):
    list_display = ('officer', 'item_name', 'quantity', 'urgency')
    list_filter = ('urgency',)
