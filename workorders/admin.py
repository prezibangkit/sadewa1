from django.contrib import admin
from .models import WorkTemplate, WorkEntry, WorkPdf, LaporPAReport, LaporPAOperationalItem, LaporPASetting


@admin.register(WorkTemplate)
class WorkTemplateAdmin(admin.ModelAdmin):
    list_display = ('title', 'role_target', 'is_active')
    list_filter = ('role_target', 'is_active')


@admin.register(WorkEntry)
class WorkEntryAdmin(admin.ModelAdmin):
    list_display = ('officer', 'work_date', 'shift', 'building', 'room', 'status')
    list_filter = ('shift', 'work_date', 'status')
    search_fields = ('officer__username', 'notes')


@admin.register(WorkPdf)
class WorkPdfAdmin(admin.ModelAdmin):
    list_display = ('work_date', 'file', 'generated_at')


@admin.register(LaporPAReport)
class LaporPAReportAdmin(admin.ModelAdmin):
    list_display = ('officer', 'report_date', 'show_kanit_signature', 'item1_kebersihan_kamar', 'pdf_updated_at', 'pdf_file')
    list_filter = ('report_date', 'show_kanit_signature', 'officer')
    search_fields = ('officer__username', 'officer__full_name', 'item8_kebersihan_lingkungan')


@admin.register(LaporPAOperationalItem)
class LaporPAOperationalItemAdmin(admin.ModelAdmin):
    list_display = ('order', 'title', 'input_type', 'is_active', 'legacy_key')
    list_filter = ('input_type', 'is_active')
    search_fields = ('title', 'description', 'legacy_key')
    ordering = ('order', 'id')


@admin.register(LaporPASetting)
class LaporPASettingAdmin(admin.ModelAdmin):
    list_display = ('id', 'show_kanit_signature', 'operational_items_initialized', 'updated_at', 'updated_by')
