from django.contrib import admin
from .models import (
    FoodMenu, TodayMenu, MenuPoll, FoodAllergy,
    PaidFoodItem, PaidFoodOrder, PaidFoodOrderLine, PaidFoodChat, PaymentSetting,
    FoodQCInspection, FoodQCSetting, FoodQCCategory, FoodQCItem
)


@admin.register(FoodMenu)
class FoodMenuAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('name',)


@admin.register(TodayMenu)
class TodayMenuAdmin(admin.ModelAdmin):
    list_display = ('date', 'meal_time', 'set_by', 'photo_size')
    list_filter = ('meal_time', 'date')


@admin.register(MenuPoll)
class MenuPollAdmin(admin.ModelAdmin):
    list_display = ('date', 'menu', 'voter', 'created_at')
    list_filter = ('date',)


@admin.register(FoodAllergy)
class FoodAllergyAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'training_name', 'start_date', 'end_date', 'allergy_note')
    search_fields = ('full_name', 'allergy_note')


@admin.register(PaidFoodItem)
class PaidFoodItemAdmin(admin.ModelAdmin):
    list_display = ('name', 'category', 'price', 'owner', 'is_available')
    list_filter = ('category', 'is_available')
    search_fields = ('name',)


class PaidFoodOrderLineInline(admin.TabularInline):
    model = PaidFoodOrderLine
    extra = 0


@admin.register(PaidFoodOrder)
class PaidFoodOrderAdmin(admin.ModelAdmin):
    list_display = ('order_code', 'buyer_name', 'room_info', 'total_price', 'status', 'created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('order_code', 'buyer_name')
    inlines = [PaidFoodOrderLineInline]


@admin.register(PaidFoodChat)
class PaidFoodChatAdmin(admin.ModelAdmin):
    list_display = ('order', 'sender', 'sent_at')


@admin.register(PaymentSetting)
class PaymentSettingAdmin(admin.ModelAdmin):
    list_display = ('id', 'is_qris_visible')


@admin.register(FoodQCInspection)
class FoodQCInspectionAdmin(admin.ModelAdmin):
    list_display = ('date', 'meal_time', 'inspector_name', 'is_all_passed', 'pdf_updated_at', 'pdf_file')
    list_filter = ('date', 'meal_time')
    search_fields = ('menu_name', 'inspector_name')


@admin.register(FoodQCSetting)
class FoodQCSettingAdmin(admin.ModelAdmin):
    list_display = ('id', 'qc_items_initialized', 'updated_at')


@admin.register(FoodQCCategory)
class FoodQCCategoryAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'order', 'is_active', 'updated_at')
    list_filter = ('is_active',)
    ordering = ('order', 'id')


@admin.register(FoodQCItem)
class FoodQCItemAdmin(admin.ModelAdmin):
    list_display = ('id', 'category', 'name', 'order', 'is_active', 'legacy_field', 'updated_at')
    list_filter = ('category', 'is_active')
    search_fields = ('name', 'target')
    ordering = ('category__order', 'order', 'id')
