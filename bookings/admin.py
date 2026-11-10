from django.contrib import admin
from .models import BookingRequest, Reservation, BedNight, ActualCheckout, InternalOrder, TOAssignment, BookingSetting, BookingFormPhoto


@admin.register(BookingRequest)
class BookingRequestAdmin(admin.ModelAdmin):
    list_display = ('code', 'requester_name', 'requester_wa', 'rooms_requested', 'room_type_preference', 'check_in', 'check_out', 'status', 'created_at')
    list_filter = ('status', 'room_type_preference', 'source')
    search_fields = ('code', 'requester_name', 'requester_wa', 'requester_nik')


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = ('code', 'guest_name', 'guest_wa', 'room', 'bed', 'room_type', 'check_in', 'check_out', 'status', 'extra_bed')
    list_filter = ('status', 'room_type', 'extra_bed', 'room__building')
    search_fields = ('code', 'guest_name', 'guest_wa', 'room__key')


@admin.register(BedNight)
class BedNightAdmin(admin.ModelAdmin):
    list_display = ('bed', 'date', 'reservation')
    list_filter = ('date', 'bed__room__building')
    search_fields = ('bed__room__key', 'reservation__code', 'reservation__guest_name')


@admin.register(ActualCheckout)
class ActualCheckoutAdmin(admin.ModelAdmin):
    list_display = ('guest_name', 'room', 'bed', 'check_in', 'scheduled_checkout', 'actual_checkout_at', 'source')
    list_filter = ('room__building', 'actual_checkout_at')
    search_fields = ('guest_name', 'room__key')


@admin.register(InternalOrder)
class InternalOrderAdmin(admin.ModelAdmin):
    list_display = ('code', 'guest_name', 'room', 'bed', 'check_in', 'check_out', 'status')
    list_filter = ('status',)
    search_fields = ('code', 'guest_name')


@admin.register(TOAssignment)
class TOAssignmentAdmin(admin.ModelAdmin):
    list_display = ('to_user', 'training_name', 'check_in', 'check_out', 'status', 'share_token')
    list_filter = ('status',)
    search_fields = ('to_user__username', 'training_name', 'share_token')


@admin.register(BookingSetting)
class BookingSettingAdmin(admin.ModelAdmin):
    list_display = ('check_in_time', 'check_out_time', 'auto_checkin_enabled', 'auto_checkout_enabled', 'updated_at', 'updated_by')


@admin.register(BookingFormPhoto)
class BookingFormPhotoAdmin(admin.ModelAdmin):
    list_display = ('title', 'position', 'order', 'badge_text', 'link_url', 'is_active', 'updated_at')
    list_filter = ('position', 'is_active')
    search_fields = ('title', 'description', 'link_url')
