from django.urls import path
from . import views

urlpatterns = [
    path('display/', views.display_fullscreen_view, name='display_fullscreen'),
    # APIs
    path('api/display/live/', views.DisplayLiveVersionAPIView.as_view(), name='api_display_live'),
    path('api/display/config/', views.DisplayConfigAPIView.as_view(), name='api_display_config'),
    path('api/display/columns/', views.DashboardColumnsAPIView.as_view(), name='api_display_columns'),
]
