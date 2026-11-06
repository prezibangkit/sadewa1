from django.urls import path
from . import views

urlpatterns = [
    # API Polling & Aksi Lonceng Real-time
    path('api/notifications/unread/', views.unread_notifications_api, name='api_notifications_unread'),
    path('api/notifications/mark-read/', views.mark_notification_read_api, name='api_notifications_mark_read'),
    path('api/notifications/delete/', views.delete_notification_api, name='api_notifications_delete'),
    path('api/notifications/fonnte-groups/', views.fetch_fonnte_groups_api, name='api_notifications_fonnte_groups'),

    # Halaman Riwayat, Pengalihan & Pengaturan
    path('notifications/', views.notification_history_view, name='notification_history'),
    path('notifications/delete/', views.notification_delete_view, name='notification_delete'),
    path('notifications/<int:pk>/buka/', views.notification_open_redirect_view, name='notification_open'),
    path('notifications/pengaturan/', views.notification_settings_view, name='notification_settings'),

    # PWA & Service Worker Desktop Notification
    path('sw.js', views.service_worker_view, name='service_worker'),
    path('manifest.json', views.manifest_view, name='manifest'),
]
