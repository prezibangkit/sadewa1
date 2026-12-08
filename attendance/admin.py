from django.contrib import admin
from .models import (
    AttendanceSession,
    AttendanceGeofenceSetting,
    AttendanceRecapSetting,
    DutySchedulePlan,
    DutySchedulePersonnel,
    DutyScheduleEntry,
    DutyHoliday,
)


@admin.register(AttendanceGeofenceSetting)
class AttendanceGeofenceSettingAdmin(admin.ModelAdmin):
    list_display = ('location_name', 'latitude', 'longitude', 'radius_meters', 'is_active', 'updated_by', 'updated_at')


@admin.register(AttendanceRecapSetting)
class AttendanceRecapSettingAdmin(admin.ModelAdmin):
    list_display = ('late_tolerance_minutes', 'updated_by', 'updated_at')


@admin.register(AttendanceSession)
class AttendanceSessionAdmin(admin.ModelAdmin):
    list_display = ('officer', 'work_date', 'shift', 'departure_at', 'return_at')
    list_filter = ('shift', 'work_date')
    search_fields = ('officer__username', 'officer__full_name')


@admin.register(DutySchedulePlan)
class DutySchedulePlanAdmin(admin.ModelAdmin):
    list_display = ('year', 'month', 'scheme_preset', 'rotation_pattern', 'shift_quotas', 'enforce_attendance', 'updated_at')
    list_filter = ('year', 'scheme_preset', 'enforce_attendance')


@admin.register(DutySchedulePersonnel)
class DutySchedulePersonnelAdmin(admin.ModelAdmin):
    list_display = ('plan', 'officer', 'display_name', 'allowed_shifts', 'order', 'rotation_offset')
    list_filter = ('plan',)
    search_fields = ('officer__username', 'officer__full_name', 'display_name')


@admin.register(DutyScheduleEntry)
class DutyScheduleEntryAdmin(admin.ModelAdmin):
    list_display = ('work_date', 'officer', 'shift_code', 'is_manual_override', 'plan')
    list_filter = ('shift_code', 'is_manual_override', 'plan')
    search_fields = ('officer__username', 'officer__full_name')


@admin.register(DutyHoliday)
class DutyHolidayAdmin(admin.ModelAdmin):
    list_display = ('holiday_date', 'name', 'category', 'is_active')
    list_filter = ('category', 'is_active')
    search_fields = ('name',)
