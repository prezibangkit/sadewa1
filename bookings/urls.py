from django.urls import path
from . import views

urlpatterns = [
    path('pesan-kamar/', views.public_booking_page, name='public_booking'),
    path('pemesanan/daftar/', views.booking_list_view, name='booking_list'),
    path('pemesanan/checkout-aktual/', views.actual_checkout_view, name='actual_checkout'),
    # APIs
    path('api/availability/', views.CheckAvailabilityAPIView.as_view(), name='api_availability'),
    path('api/bookings/public/', views.PublicBookingAPIView.as_view(), name='api_public_booking'),
    path('api/bookings/<int:pk>/confirm/', views.ConfirmBookingWithRoomAPIView.as_view(), name='api_confirm_booking'),
    path('api/bookings/<int:pk>/status/', views.BookingStatusUpdateAPIView.as_view(), name='api_update_booking_status'),
]
