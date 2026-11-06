from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User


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
