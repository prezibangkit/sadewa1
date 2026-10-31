from django.urls import path
from . import views

urlpatterns = [
    path('makanan/menu/', views.food_menu_view, name='food_menu'),
    path('makanan/polling/', views.food_poll_view, name='food_poll'),
    path('makanan/alergi/', views.food_allergy_view, name='food_allergies'),
    path('makanan/berbayar/', views.paid_food_store_view, name='paid_food'),
    path('makanan/pesanan/', views.paid_food_orders_view, name='paid_food_orders'),
    path('makanan/qc/', views.food_qc_view, name='food_qc'),
    path('makanan/qc/<int:pk>/pdf/', views.food_qc_pdf_view, name='food_qc_pdf'),
    # APIs
    path('api/food/poll/vote/', views.VoteMenuPollAPIView.as_view(), name='api_vote_poll'),
    path('api/food/orders/<int:pk>/chat/', views.PaidFoodChatAPIView.as_view(), name='api_food_chat'),
]
