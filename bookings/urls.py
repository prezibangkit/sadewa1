from django.urls import path
from . import views

urlpatterns = [
    path('pesan-kamar/', views.public_booking_page, name='public_booking'),
    path('pesan-kamar/invoice/<str:code>/', views.public_booking_invoice_view, name='public_booking_invoice'),
    path('pemesanan/daftar/', views.booking_list_view, name='booking_list'),
    path('pemesanan/diklat-to/', views.to_quota_list_view, name='to_quota_list'),
    path('pemesanan/checkout-aktual/', views.actual_checkout_view, name='actual_checkout'),
    path('diklat/export/', views.to_export_participants_view, name='to_export_participants'),
    path('diklat/<str:token>/', views.to_shared_form_view, name='to_shared_form'),
    path('diklat/<str:token>/qr.png', views.to_shared_qr_image_view, name='to_shared_qr_image'),
    # APIs
    path('api/availability/', views.CheckAvailabilityAPIView.as_view(), name='api_availability'),
    path('api/bookings/public/', views.PublicBookingAPIView.as_view(), name='api_public_booking'),
    path('api/bookings/public/status/', views.PublicBookingStatusAPIView.as_view(), name='api_public_booking_status'),
    path('api/bookings/<int:pk>/confirm/', views.ConfirmBookingWithRoomAPIView.as_view(), name='api_confirm_booking'),
    path('api/bookings/<int:pk>/status/', views.BookingStatusUpdateAPIView.as_view(), name='api_update_booking_status'),
    path('api/bookings/settings/', views.BookingSettingsAPIView.as_view(), name='api_booking_settings'),
    path('api/bookings/settings/run-auto/', views.RunAutoCheckInOutAPIView.as_view(), name='api_run_auto_checkin_checkout'),
    path('api/bookings/delete/', views.BookingDeleteAPIView.as_view(), name='api_delete_bookings'),
    path('api/bookings/<int:pk>/delete/', views.BookingDeleteAPIView.as_view(), name='api_delete_booking'),
    path('api/reservations/bulk-checkout/', views.ReservationBulkCheckoutAPIView.as_view(), name='api_reservation_bulk_checkout'),
    path('api/reservations/<int:pk>/checkout/', views.ReservationBulkCheckoutAPIView.as_view(), name='api_reservation_checkout'),
    path('api/reservations/delete/', views.ReservationDeleteAPIView.as_view(), name='api_delete_reservations'),
    path('api/reservations/<int:pk>/delete/', views.ReservationDeleteAPIView.as_view(), name='api_delete_reservation'),
    path('api/bookings/to-requests/', views.TOQuotaRequestCreateAPIView.as_view(), name='api_to_request_create'),
    path('api/bookings/to-requests/<int:pk>/confirm/', views.TOQuotaConfirmAPIView.as_view(), name='api_to_request_confirm'),
    path('api/bookings/to-requests/<int:pk>/status/', views.TOQuotaStatusUpdateAPIView.as_view(), name='api_to_request_status'),
    path('api/bookings/to-requests/<int:pk>/delete/', views.TOQuotaDeleteAPIView.as_view(), name='api_to_request_delete'),
    path('api/diklat/<str:token>/participants/', views.TOSharedParticipantAPIView.as_view(), name='api_to_shared_participants'),
    path('api/diklat/<str:token>/participants/<int:rsv_id>/manage/', views.TOSharedParticipantManageAPIView.as_view(), name='api_to_shared_participant_manage'),
]
