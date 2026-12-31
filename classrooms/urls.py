from django.urls import path
from . import views

urlpatterns = [
    path('classroom/', views.classroom_dashboard_view, name='classroom_dashboard'),
    path('classroom/daftar/', views.classroom_list_view, name='classroom_list'),
    path('classroom/<int:pk>/denah/', views.classroom_designer_view, name='classroom_designer'),
    path('classroom/jadwal/', views.classroom_schedule_view, name='classroom_schedule'),
    path('classroom/analitik/', views.classroom_analytics_view, name='classroom_analytics'),
    path('classroom/analitik/export/', views.classroom_analytics_export_view, name='classroom_analytics_export'),

    # API Endpoints
    path('api/classrooms/create/', views.api_classroom_create, name='api_classroom_create'),
    path('api/classrooms/settings/toggle-add-button/', views.api_classroom_toggle_add_button, name='api_classroom_toggle_add_button'),
    path('api/classrooms/<int:pk>/update/', views.api_classroom_update, name='api_classroom_update'),
    path('api/classrooms/<int:pk>/delete/', views.api_classroom_delete, name='api_classroom_delete'),
    path('api/classrooms/<int:pk>/layout/', views.api_classroom_layout_save, name='api_classroom_layout_save'),
    path('api/classrooms/<int:pk>/layout/preset/', views.api_classroom_layout_preset, name='api_classroom_layout_preset'),
    path('api/classrooms/usages/create/', views.api_classroom_usage_create, name='api_classroom_usage_create'),
    path('api/classrooms/usages/<int:pk>/update/', views.api_classroom_usage_update, name='api_classroom_usage_update'),
    path('api/classrooms/usages/<int:pk>/delete/', views.api_classroom_usage_delete, name='api_classroom_usage_delete'),
]
