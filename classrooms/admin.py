from django.contrib import admin
from .models import Classroom, ClassroomSetting, ClassroomUsage


@admin.register(Classroom)
class ClassroomAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'location', 'capacity', 'layout_type', 'is_active', 'order')
    list_filter = ('layout_type', 'is_active')
    search_fields = ('name', 'code', 'location', 'description')
    ordering = ('order', 'name')


@admin.register(ClassroomUsage)
class ClassroomUsageAdmin(admin.ModelAdmin):
    list_display = ('classroom', 'training_name', 'usage_mode', 'start_date', 'end_date', 'participants_count', 'pic_name')
    list_filter = ('usage_mode', 'classroom', 'start_date')
    search_fields = ('training_name', 'pic_name', 'source_ref', 'classroom__name')
    ordering = ('-start_date', 'classroom__name')


@admin.register(ClassroomSetting)
class ClassroomSettingAdmin(admin.ModelAdmin):
    list_display = ('show_add_classroom_button', 'updated_by', 'updated_at')
    list_filter = ('show_add_classroom_button',)
