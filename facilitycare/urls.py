from django.urls import path
from . import views

urlpatterns = [
    path('pemeliharaan/perawatan-fasilitas/', views.facilitycare_view, name='facility_care'),
]
