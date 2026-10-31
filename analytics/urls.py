from django.urls import path
from . import views

urlpatterns = [
    path('diagram/', views.analytics_page_view, name='analytics_diagram'),
    path('analytics/', views.analytics_page_view, name='analytics_page_alt'),
    # APIs
    path('api/analytics/summary/', views.AnalyticsSummaryAPIView.as_view(), name='api_analytics_summary'),
    path('api/analytics/settings/', views.AnalyticsSettingsAPIView.as_view(), name='api_analytics_settings'),
]
