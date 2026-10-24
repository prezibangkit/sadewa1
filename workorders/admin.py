from django.contrib import admin
from .models import WorkTemplate, WorkEntry, WorkPdf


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
