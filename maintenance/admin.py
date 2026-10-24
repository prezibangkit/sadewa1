from django.contrib import admin
from .models import DamageReport


@admin.register(DamageReport)
class DamageReportAdmin(admin.ModelAdmin):
    list_display = ('code', 'location_name', 'reporter_name', 'progress', 'reported_at', 'completed_at', 'repair_officer')
    list_filter = ('progress', 'reported_at')
    search_fields = ('code', 'room__key', 'other_area', 'reporter_name', 'description')
