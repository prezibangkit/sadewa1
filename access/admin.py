from django.contrib import admin
from .models import MenuPermission, ActionPermission, DisplayAccess, FoodAccess


@admin.register(MenuPermission)
class MenuPermissionAdmin(admin.ModelAdmin):
    list_display = ('role', 'menu_key', 'level', 'custom_allowed')
    list_filter = ('role', 'level', 'custom_allowed')
    search_fields = ('role', 'menu_key')


@admin.register(ActionPermission)
class ActionPermissionAdmin(admin.ModelAdmin):
    list_display = ('role', 'menu_key', 'action', 'allowed')
    list_filter = ('role', 'action', 'allowed')
    search_fields = ('role', 'menu_key')


@admin.register(DisplayAccess)
class DisplayAccessAdmin(admin.ModelAdmin):
    list_display = ('role', 'can_open', 'controls_own')
    list_filter = ('can_open', 'controls_own')


@admin.register(FoodAccess)
class FoodAccessAdmin(admin.ModelAdmin):
    list_display = ('role', 'toolbar_key', 'allowed')
    list_filter = ('role', 'allowed')
    search_fields = ('role', 'toolbar_key')
