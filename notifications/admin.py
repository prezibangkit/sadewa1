from django.contrib import admin
from .models import NotificationLog


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    list_display = ('target_wa', 'status', 'booking_code', 'created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('target_wa', 'message', 'booking_code')
