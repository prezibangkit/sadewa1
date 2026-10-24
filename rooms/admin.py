from django.contrib import admin
from .models import Building, Room, Bed, RoomHold, RoomHistory


@admin.register(Building)
class BuildingAdmin(admin.ModelAdmin):
    list_display = ('name', 'room_type', 'visible', 'order')
    list_filter = ('room_type', 'visible')
    ordering = ('order', 'name')


class BedInline(admin.TabularInline):
    model = Bed
    extra = 0


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ('key', 'building', 'number', 'status', 'bed_count', 'single_bed_only', 'occupant_summary')
    list_filter = ('building', 'status', 'single_bed_only')
    search_fields = ('key', 'number', 'occupant_summary')
    inlines = [BedInline]


@admin.register(Bed)
class BedAdmin(admin.ModelAdmin):
    list_display = ('room', 'code', 'is_occupied', 'current_occupant')
    list_filter = ('is_occupied', 'room__building')
    search_fields = ('room__key', 'code', 'current_occupant')


@admin.register(RoomHold)
class RoomHoldAdmin(admin.ModelAdmin):
    list_display = ('room', 'status', 'start', 'end', 'duration_mode', 'duration_hours', 'is_active')
    list_filter = ('status', 'is_active', 'duration_mode')
    search_fields = ('room__key', 'note')


@admin.register(RoomHistory)
class RoomHistoryAdmin(admin.ModelAdmin):
    list_display = ('room', 'bed', 'occupant_name', 'action', 'check_in', 'check_out', 'created_at')
    list_filter = ('action', 'room__building')
    search_fields = ('room__key', 'occupant_name', 'action')
