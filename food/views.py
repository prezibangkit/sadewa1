from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework import status
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from .models import (
    FoodMenu, TodayMenu, MenuPoll, FoodAllergy,
    PaidFoodItem, PaidFoodOrder, PaidFoodOrderLine, PaidFoodChat, PaymentSetting
)
from display.models import ChangeStamp


class VoteMenuPollAPIView(APIView):
    """
    Pemungutan suara polling makanan harian (F-MK-2).
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        menu_id = request.data.get('menu_id')
        if not menu_id:
            return Response({'error': 'Pilih menu makanan.'}, status=status.HTTP_400_BAD_REQUEST)

        menu = get_object_or_404(FoodMenu, pk=menu_id)
        today = timezone.localdate()

        poll, created = MenuPoll.objects.update_or_create(
            date=today,
            voter=request.user,
            defaults={'menu': menu}
        )

        ChangeStamp.bump('poll')
        return Response({'message': f"Suara Anda untuk menu '{menu.name}' berhasil dicatat."})


class PaidFoodChatAPIView(APIView):
    """
    Kirim pesan chat dua arah penjual dan pembeli (F-MK-4).
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        order = get_object_or_404(PaidFoodOrder, pk=pk)
        message = request.data.get('message', '').strip()
        if not message:
            return Response({'error': 'Pesan tidak boleh kosong.'}, status=status.HTTP_400_BAD_REQUEST)

        chat = PaidFoodChat.objects.create(
            order=order,
            sender=request.user,
            message=message
        )
        return Response({
            'message_id': chat.id,
            'sender': chat.sender.username,
            'text': chat.message,
            'sent_at': chat.sent_at.strftime('%H:%M'),
        })


@login_required
def food_menu_view(request):
    """
    Katalog Menu Makanan & Menu Hari Ini (F-MK-1).
    """
    today = timezone.localdate()
    today_menus = TodayMenu.objects.filter(date=today).prefetch_related('menus')
    all_menus = FoodMenu.objects.filter(is_active=True)
    return render(request, 'food/menu_list.html', {
        'today_menus': today_menus,
        'all_menus': all_menus,
    })


@login_required
def food_poll_view(request):
    """
    Polling Makanan Harian (F-MK-2).
    """
    today = timezone.localdate()
    menus = FoodMenu.objects.filter(is_active=True)
    my_vote = MenuPoll.objects.filter(date=today, voter=request.user).first()
    
    # Hitung perolehan suara hari ini
    poll_results = []
    for m in menus:
        cnt = MenuPoll.objects.filter(date=today, menu=m).count()
        poll_results.append({'menu': m, 'votes': cnt})

    return render(request, 'food/poll.html', {
        'menus': menus,
        'my_vote': my_vote,
        'poll_results': poll_results,
    })


@login_required
def food_allergy_view(request):
    """
    Daftar Alergi Makanan Tamu / Peserta Diklat (F-MK-3).
    """
    if request.method == 'POST':
        full_name = request.POST.get('full_name')
        training_name = request.POST.get('training_name', '')
        start_date = request.POST.get('start_date')
        end_date = request.POST.get('end_date')
        note = request.POST.get('allergy_note')
        recom = request.POST.get('food_recommendation', '')

        FoodAllergy.objects.create(
            user=request.user,
            full_name=full_name,
            training_name=training_name,
            start_date=start_date,
            end_date=end_date,
            allergy_note=note,
            food_recommendation=recom
        )
        messages.success(request, 'Data alergi makanan berhasil dicatat!')
        return redirect('food_allergies')

    allergies = FoodAllergy.objects.all()
    return render(request, 'food/allergies.html', {'allergies': allergies})


@login_required
def paid_food_store_view(request):
    """
    Katalog Makanan Berbayar & Pemesanan (F-MK-4).
    Kategori: Makanan, Minuman, Snack, Oleh-Oleh (B11).
    """
    category = request.GET.get('category')
    items_qs = PaidFoodItem.objects.filter(is_available=True)
    if category:
        items_qs = items_qs.filter(category=category)

    payment_setting = PaymentSetting.objects.first()
    return render(request, 'food/paid_store.html', {
        'items': items_qs,
        'selected_category': category,
        'payment_setting': payment_setting,
    })


@login_required
def paid_food_orders_view(request):
    """
    Daftar Pesanan Makanan Berbayar & Chat Penjual/Pembeli (F-MK-4).
    """
    if request.user.role in ['Admin', 'Penjual']:
        orders = PaidFoodOrder.objects.all().prefetch_related('items', 'chats')
    else:
        orders = PaidFoodOrder.objects.filter(buyer=request.user).prefetch_related('items', 'chats')

    return render(request, 'food/paid_orders.html', {'orders': orders})
