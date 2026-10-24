from django.contrib import admin
from .models import AttendanceSession


@admin.register(AttendanceSession)
class AttendanceSessionAdmin(admin.ModelAdmin):
    list_display = ('officer', 'work_date', 'shift', 'departure_at', 'return_at')
    list_filter = ('shift', 'work_date')
    search_fields = ('officer__username', 'officer__full_name')
