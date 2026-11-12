from django.contrib import admin
from .models import CareTemplate, CareState, CareReport, CarePdf, FacilityMaintenanceReport


@admin.register(FacilityMaintenanceReport)
class FacilityMaintenanceReportAdmin(admin.ModelAdmin):
    list_display = ('category', 'location_summary', 'officer', 'check_date', 'status', 'is_routine_maintenance', 'next_maintenance_date')
    list_filter = ('category', 'status', 'is_routine_maintenance', 'check_date', 'building')
    search_fields = ('officer__username', 'officer__full_name', 'location_manual', 'bagian_lain', 'notes')
    date_hierarchy = 'check_date'


@admin.register(CareTemplate)
class CareTemplateAdmin(admin.ModelAdmin):
    list_display = ('title', 'category')
    list_filter = ('category',)


@admin.register(CareState)
class CareStateAdmin(admin.ModelAdmin):
    list_display = ('template', 'building', 'room', 'action_default')
    list_filter = ('building', 'template__category')


@admin.register(CareReport)
class CareReportAdmin(admin.ModelAdmin):
    list_display = ('care_state', 'officer', 'check_date', 'status')
    list_filter = ('status', 'check_date')
    search_fields = ('officer__username', 'notes')


@admin.register(CarePdf)
class CarePdfAdmin(admin.ModelAdmin):
    list_display = ('month', 'year', 'file', 'generated_at')
