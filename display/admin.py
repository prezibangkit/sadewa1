from django.contrib import admin
from .models import DisplayConfig, DashboardColumnConfig, ChangeStamp


@admin.register(DisplayConfig)
class DisplayConfigAdmin(admin.ModelAdmin):
    list_display = ('scope', 'version', 'updated_at')


@admin.register(DashboardColumnConfig)
class DashboardColumnConfigAdmin(admin.ModelAdmin):
    list_display = ('id', 'version', 'updated_at')


@admin.register(ChangeStamp)
class ChangeStampAdmin(admin.ModelAdmin):
    list_display = ('component', 'version', 'updated_at')
