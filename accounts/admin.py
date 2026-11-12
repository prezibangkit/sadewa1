from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User, UserLiveSession, RoleDefinition


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'full_name', 'role', 'status', 'nik', 'phone_wa', 'profile_photo', 'is_approved')
    list_filter = ('role', 'status', 'is_staff', 'is_superuser')
    search_fields = ('username', 'full_name', 'nik', 'phone_wa')
    fieldsets = UserAdmin.fieldsets + (
        ('Informasi Tambahan SADEWA', {
            'fields': ('full_name', 'role', 'status', 'nik', 'phone_wa', 'profile_photo', 'approved_by', 'approved_at', 'must_change_password')
        }),
    )


@admin.register(UserLiveSession)
class UserLiveSessionAdmin(admin.ModelAdmin):
    list_display = ('user', 'session_key', 'ip_address', 'device_type', 'browser', 'os_name', 'last_path', 'last_activity', 'is_active')
    list_filter = ('is_active', 'device_type', 'os_name', 'browser')
    search_fields = ('user__username', 'user__full_name', 'ip_address', 'last_path', 'last_page_name')
    readonly_fields = ('login_time', 'last_activity')


@admin.register(RoleDefinition)
class RoleDefinitionAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'badge_color', 'is_system', 'created_at')
    list_filter = ('is_system', 'badge_color')
    search_fields = ('code', 'name', 'description')


