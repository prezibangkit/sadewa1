from django.urls import path
from . import views

urlpatterns = [
    # Katalog & Operasional Internal
    path('makanan/menu/', views.food_menu_view, name='food_menu'),
    path('makanan/polling/', views.food_poll_view, name='food_poll'),
    path('makanan/alergi/', views.food_allergy_view, name='food_allergies'),
    path('makanan/berbayar/', views.paid_food_store_view, name='paid_food'),
    path('makanan/pesanan/', views.paid_food_orders_view, name='paid_food_orders'),
    path('makanan/qc/', views.food_qc_view, name='food_qc'),
    path('makanan/qc/kategori/tambah/', views.food_qc_category_create, name='food_qc_category_create'),
    path('makanan/qc/kategori/<int:pk>/ubah/', views.food_qc_category_update, name='food_qc_category_update'),
    path('makanan/qc/kategori/<int:pk>/hapus/', views.food_qc_category_delete, name='food_qc_category_delete'),
    path('makanan/qc/kategori/<int:pk>/urutan/', views.food_qc_category_reorder, name='food_qc_category_reorder'),
    path('makanan/qc/poin/tambah/', views.food_qc_item_create, name='food_qc_item_create'),
    path('makanan/qc/poin/<int:pk>/ubah/', views.food_qc_item_update, name='food_qc_item_update'),
    path('makanan/qc/poin/<int:pk>/hapus/', views.food_qc_item_delete, name='food_qc_item_delete'),
    path('makanan/qc/poin/<int:pk>/urutan/', views.food_qc_item_reorder, name='food_qc_item_reorder'),
    path('makanan/qc/pengaturan-ttd/', views.food_qc_signature_setting_update, name='food_qc_signature_setting_update'),
    path('makanan/qc/<int:pk>/pdf/', views.food_qc_pdf_view, name='food_qc_pdf'),

    # Layanan Pemesanan Publik (Tanpa Login / Tamu / Peserta Diklat)
    path('pesan-makanan/', views.public_paid_food_store_view, name='public_paid_food'),
    path('pesan-makanan/pesanan/<str:order_code>/', views.public_paid_food_order_detail_view, name='public_paid_food_order_detail'),
    path('makanan/public-qr.png', views.public_paid_food_qr_image_view, name='public_paid_food_qr_image'),

    # APIs Internal & Publik
    path('api/food/poll/vote/', views.VoteMenuPollAPIView.as_view(), name='api_vote_poll'),
    path('api/food/orders/<int:pk>/chat/', views.PaidFoodChatAPIView.as_view(), name='api_food_chat'),
    path('api/food/public/orders/<str:order_code>/chat/', views.PublicPaidFoodChatAPIView.as_view(), name='api_public_food_chat'),
]
