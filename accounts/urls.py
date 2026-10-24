from django.urls import path
from . import views

urlpatterns = [
    path('login/', views.login_view, name='login'),
    path('login/nik/', views.login_nik_view, name='login_nik'),
    path('register/', views.register_view, name='register'),
    path('logout/', views.logout_view, name='logout'),
    path('akun/ganti-password/', views.change_password_view, name='change_password'),
    path('administrasi/akun/', views.account_management_view, name='account_management'),
]
