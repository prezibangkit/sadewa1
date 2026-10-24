from django.contrib import admin
from .models import CareTemplate, CareState, CareReport, CarePdf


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
