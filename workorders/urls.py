from django.urls import path
from . import views

urlpatterns = [
    path('pemeliharaan/lembar-kerja/', views.workorders_view, name='workorders'),
]
