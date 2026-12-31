"""
URL configuration for sadewa project (Sistem Administrasi dan Sewa Asrama BP3 Curug).
"""

import os
from django.contrib import admin
from django.urls import path, include, re_path
from django.views.static import serve
from django.views.decorators.cache import cache_control
from django.http import FileResponse, HttpResponse
from django.conf import settings
from django.conf.urls.static import static


@cache_control(public=True, max_age=86400)
def favicon_view(request):
    icon_path = os.path.join(settings.BASE_DIR, 'static', 'image', 'logo1.png')
    if os.path.exists(icon_path):
        return FileResponse(open(icon_path, 'rb'), content_type='image/png')
    return HttpResponse(status=204)


cached_media_serve = cache_control(public=True, max_age=3600)(serve)

urlpatterns = [
    path('admin/', admin.site.urls),
    path('favicon.ico', favicon_view, name='favicon'),

    # Modul SADEWA
    path('', include('rooms.urls')),
    path('', include('classrooms.urls')),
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
    re_path(r'^media/(?P<path>.*)$', cached_media_serve, {'document_root': settings.MEDIA_ROOT}),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
