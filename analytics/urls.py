from django.urls import path
from . import views

urlpatterns = [
    path('diagram/', views.analytics_page_view, name='analytics_diagram'),
    path('analytics/', views.analytics_page_view, name='analytics_page_alt'),
    # Export Okupansi sesuai Filter Periode
    path('analytics/export/occupancy/excel/', views.export_occupancy_excel_view, name='analytics_export_occupancy_excel'),
    path('analytics/export/occupancy/pdf/', views.export_occupancy_pdf_view, name='analytics_export_occupancy_pdf'),
    # APIs
    path('api/analytics/summary/', views.AnalyticsSummaryAPIView.as_view(), name='api_analytics_summary'),
    path('api/analytics/settings/', views.AnalyticsSettingsAPIView.as_view(), name='api_analytics_settings'),
]
