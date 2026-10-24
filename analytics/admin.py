from django.contrib import admin
from .models import AnalyticsSetting


@admin.register(AnalyticsSetting)
class AnalyticsSettingAdmin(admin.ModelAdmin):
    list_display = ('id', 'target_occupancy', 'target_revenue', 'trend_range', 'updated_at')
