from django.urls import path
from . import views
from . import backup_views

urlpatterns = [
    path('login/', views.login_view, name='login'),
    path('login/penghuni/', views.login_resident_view, name='login_resident'),
    path('login/nik/', views.login_resident_view, name='login_nik'),
    path('register/', views.register_view, name='register'),
    path('logout/', views.logout_view, name='logout'),
    path('akun/profil/', views.user_profile_view, name='user_profile'),
    path('akun/ganti-foto/', views.update_my_photo_view, name='update_my_photo'),
    path('akun/ganti-password/', views.change_password_view, name='change_password'),
    path('akun/kembali-admin/', views.stop_impersonation_view, name='stop_impersonation'),
    path('administrasi/akun/', views.account_management_view, name='account_management'),
    path('administrasi/role/', views.role_management_view, name='role_management'),
    path('administrasi/akun/live/', views.live_users_view, name='live_users'),
    path('administrasi/akun/live/terminate/<int:session_id>/', views.terminate_session_view, name='terminate_live_session'),
    path('administrasi/akun/terobos/<int:user_id>/', views.impersonate_user_view, name='impersonate_user'),
    path('administrasi/backup-gdrive/', backup_views.backup_gdrive_view, name='backup_gdrive'),
    path('administrasi/backup-gdrive/catalog/', backup_views.backup_gdrive_catalog_api, name='backup_gdrive_catalog_api'),
    path('administrasi/backup-gdrive/status/', backup_views.backup_gdrive_status_api, name='backup_gdrive_status_api'),
    path('administrasi/backup-gdrive/run/', backup_views.backup_gdrive_run_api, name='backup_gdrive_run_api'),
    path('api/live-status/users/', views.live_users_api, name='api_live_users'),
    path('api/live-status/ping/', views.live_user_ping_api, name='api_live_user_ping'),
]
