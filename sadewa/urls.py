"""
URL configuration for sadewa project (Sistem Administrasi dan Sewa Asrama BP3 Curug).
"""

from django.contrib import admin
from django.urls import path, include, re_path
from django.views.static import serve
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),

    # Modul SADEWA
    path('', include('rooms.urls')),
    path('', include('accounts.urls')),
    path('', include('access.urls')),
    path('', include('bookings.urls')),
    path('', include('billing.urls')),
    path('', include('attendance.urls')),
    path('', include('maintenance.urls')),
    path('', include('workorders.urls')),
    path('', include('facilitycare.urls')),
    path('', include('food.urls')),
    path('', include('info.urls')),
    path('', include('display.urls')),
    path('', include('analytics.urls')),
    path('', include('notifications.urls')),
]

urlpatterns += [
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
