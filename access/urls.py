from django.urls import path
from . import views

urlpatterns = [
    path('administrasi/hak-akses/', views.access_settings_view, name='access_settings'),
]
