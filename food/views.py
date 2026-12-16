import base64
import json
from datetime import datetime, time
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework import status
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.files.base import ContentFile
from django.db.models import Max
from django.http import FileResponse, HttpResponse, HttpResponseForbidden
from django.utils import timezone
from .models import (
    FoodMenu, TodayMenu, MenuPoll, FoodAllergy,
    PaidFoodItem, PaidFoodOrder, PaidFoodOrderLine, PaidFoodChat, PaymentSetting,
    FoodQCInspection, FoodQCCategory, FoodQCItem, FoodQCSetting
)
from .qc_pdf_generator import save_food_qc_pdf_file, generate_food_qc_pdf_bytes, compress_qc_photo_bytes
from .services import apply_qc_checklist_post, build_structured_qc_items, ensure_default_qc_items
from access.permissions import can_view, can_do
from display.models import ChangeStamp


def _apply_qc_photo_slot(inspection_obj, slot_num, request, post_date, post_sesi):
    """
    Menyimpan Foto Dokumentasi QC (slot 1 atau 2) baik dari hasil kamera/kompresi lokal (base64)
    maupun dari unggahan file/kamera perangkat, serta mengompresi secara lokal agar PDF ringan.
    """
    field_name = f"photo_{slot_num}"
    current_field = getattr(inspection_obj, field_name, None)

    b64_data = (request.POST.get(f"photo_{slot_num}_data") or '').strip()
    uploaded_file = request.FILES.get(field_name) or request.FILES.get(f"{field_name}_camera")
    clear_flag = request.POST.get(f"clear_photo_{slot_num}") == '1'

    raw_bytes = None
    if b64_data:
        try:
            raw_str = b64_data.split('base64,', 1)[1] if 'base64,' in b64_data else b64_data
            raw_bytes = base64.b64decode(raw_str.strip())
        except Exception:
            raw_bytes = None
    elif uploaded_file:
        try:
            uploaded_file.seek(0)
            raw_bytes = uploaded_file.read()
        except Exception:
            raw_bytes = None

    if raw_bytes:
        try:
            compressed = compress_qc_photo_bytes(raw_bytes, max_px=960, quality=72) or raw_bytes
        except Exception:
            compressed = raw_bytes

        if current_field:
            try:
                current_field.delete(save=False)
            except Exception:
                pass

        date_str = post_date.strftime('%Y%m%d') if hasattr(post_date, 'strftime') else 'qc'
        fname = f"qc_{post_sesi.lower()}_{date_str}_foto{slot_num}.jpg"
        setattr(inspection_obj, field_name, ContentFile(compressed, name=fname))
    elif clear_flag:
        if current_field:
            try:
                current_field.delete(save=False)
            except Exception:
                pass
        setattr(inspection_obj, field_name, None)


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
    Kirim dan terima pesan chat dua arah penjual dan pembeli (F-MK-4).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        order = get_object_or_404(PaidFoodOrder, pk=pk)
        is_staff_role = (
            request.user.is_superuser
            or getattr(request.user, 'role', '') in ['Admin', 'Penjual', 'Kitchen', 'Petugas']
        )
        if order.buyer != request.user and not is_staff_role:
            return Response({'error': 'Tidak memiliki izin akses ke chat pesanan ini.'}, status=status.HTTP_403_FORBIDDEN)

        chats = order.chats.select_related('sender').order_by('sent_at')
        messages_data = []
        for c in chats:
            sender_name = c.sender.full_name or c.sender.username
            is_me = (c.sender_id == request.user.id)
            is_seller_or_kitchen = (
                c.sender.is_superuser
                or getattr(c.sender, 'role', '') in ['Admin', 'Penjual', 'Kitchen', 'Petugas']
            )
            messages_data.append({
                'id': c.id,
                'sender_id': c.sender_id,
                'sender_name': sender_name,
                'is_me': is_me,
                'is_staff': is_seller_or_kitchen,
                'message': c.message,
                'sent_at': timezone.localtime(c.sent_at).strftime('%d/%m %H:%M'),
            })

        return Response({
            'order_id': order.id,
            'order_code': order.order_code,
            'status': order.status,
            'buyer_name': order.buyer_name,
            'buyer_phone': order.buyer_phone,
            'messages': messages_data
        })

    def post(self, request, pk):
        order = get_object_or_404(PaidFoodOrder, pk=pk)
        is_staff_role = (
            request.user.is_superuser
            or getattr(request.user, 'role', '') in ['Admin', 'Penjual', 'Kitchen', 'Petugas']
        )
        if order.buyer != request.user and not is_staff_role:
            return Response({'error': 'Tidak memiliki izin akses ke chat pesanan ini.'}, status=status.HTTP_403_FORBIDDEN)

        message = request.data.get('message', '').strip()
        if not message:
            return Response({'error': 'Pesan tidak boleh kosong.'}, status=status.HTTP_400_BAD_REQUEST)

        chat = PaidFoodChat.objects.create(
            order=order,
            sender=request.user,
            message=message
        )
        sender_name = chat.sender.full_name or chat.sender.username
        is_seller_or_kitchen = (
            chat.sender.is_superuser
            or getattr(chat.sender, 'role', '') in ['Admin', 'Penjual', 'Kitchen', 'Petugas']
        )
        return Response({
            'id': chat.id,
            'sender_id': chat.sender_id,
            'sender_name': sender_name,
            'is_me': True,
            'is_staff': is_seller_or_kitchen,
            'message': chat.message,
            'sent_at': timezone.localtime(chat.sent_at).strftime('%d/%m %H:%M'),
        })


@login_required
def food_menu_view(request):
    """
    Katalog Menu Makanan & Sajian Hari Ini (F-MK-1).
    Mendukung Tambah, Ubah, Hapus Menu Makanan dengan Nama, Foto/Gambar, dan Keterangan.
    Serta pengaturan sajian menu harian (Pagi, Siang, Malam).
    """
    can_manage_food = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas', 'Kitchen']
        or can_do(request.user, 'food_menu', 'add')
    )
    can_edit_food = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas', 'Kitchen']
        or can_do(request.user, 'food_menu', 'edit')
    )
    can_delete_food = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas', 'Kitchen']
        or can_do(request.user, 'food_menu', 'delete')
    )

    today = timezone.localdate()

    if request.method == 'POST':
        action = request.POST.get('action', 'add_menu')

        # -------------------------------------------------------------
        # 1. TAMBAH MENU MAKANAN (ADD)
        # -------------------------------------------------------------
        if action == 'add_menu':
            if not can_manage_food:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menambah menu makanan.')
                return redirect('food_menu')

            name = request.POST.get('name', '').strip()
            if not name:
                messages.error(request, 'Nama makanan wajib diisi.')
                return redirect('food_menu')

            description = request.POST.get('description', '').strip()
            is_active = request.POST.get('is_active') in ['1', 'on', 'true', True]
            if 'is_active' not in request.POST:
                is_active = True

            photo_file = request.FILES.get('photo') or request.FILES.get('image')
            if photo_file:
                ext = photo_file.name.split('.')[-1].lower() if '.' in photo_file.name else ''
                if ext not in ['jpg', 'jpeg', 'png', 'webp', 'gif']:
                    messages.error(request, 'Format gambar tidak didukung. Gunakan JPG, PNG, atau WEBP.')
                    return redirect('food_menu')
                if photo_file.size > 8 * 1024 * 1024:
                    messages.error(request, 'Ukuran foto maksimal 8 MB.')
                    return redirect('food_menu')

            menu = FoodMenu.objects.create(
                name=name,
                description=description,
                photo=photo_file,
                is_active=is_active
            )

            # Opsi: Langsung sajikan untuk menu hari ini
            serve_today_meals = request.POST.getlist('serve_today')
            for meal in serve_today_meals:
                if meal in ['Pagi', 'Siang', 'Malam']:
                    tm, _ = TodayMenu.objects.get_or_create(
                        date=today,
                        meal_time=meal,
                        defaults={'set_by': request.user}
                    )
                    tm.menus.add(menu)

            try:
                ChangeStamp.bump('food')
            except Exception:
                pass

            messages.success(request, f"Menu makanan '{name}' berhasil ditambahkan ke katalog!")
            return redirect('food_menu')

        # -------------------------------------------------------------
        # 2. UBAH MENU MAKANAN (EDIT)
        # -------------------------------------------------------------
        elif action == 'edit_menu':
            if not can_edit_food:
                messages.error(request, 'Anda tidak memiliki hak akses untuk mengubah menu makanan.')
                return redirect('food_menu')

            menu_id = request.POST.get('menu_id')
            menu = get_object_or_404(FoodMenu, pk=menu_id)

            name = request.POST.get('name', '').strip()
            if not name:
                messages.error(request, 'Nama makanan tidak boleh kosong.')
                return redirect('food_menu')

            menu.name = name
            menu.description = request.POST.get('description', '').strip()
            menu.is_active = request.POST.get('is_active') in ['1', 'on', 'true', True]

            if request.POST.get('clear_photo') == '1':
                if menu.photo:
                    try:
                        menu.photo.delete(save=False)
                    except Exception:
                        pass
                menu.photo = None

            photo_file = request.FILES.get('photo') or request.FILES.get('image')
            if photo_file:
                ext = photo_file.name.split('.')[-1].lower() if '.' in photo_file.name else ''
                if ext not in ['jpg', 'jpeg', 'png', 'webp', 'gif']:
                    messages.error(request, 'Format gambar tidak didukung. Gunakan JPG, PNG, atau WEBP.')
                    return redirect('food_menu')
                if photo_file.size > 8 * 1024 * 1024:
                    messages.error(request, 'Ukuran foto maksimal 8 MB.')
                    return redirect('food_menu')
                menu.photo = photo_file

            menu.save()
            try:
                ChangeStamp.bump('food')
            except Exception:
                pass

            messages.success(request, f"Menu makanan '{name}' berhasil diperbarui!")
            return redirect('food_menu')

        # -------------------------------------------------------------
        # 3. HAPUS MENU MAKANAN (DELETE)
        # -------------------------------------------------------------
        elif action == 'delete_menu':
            if not can_delete_food:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menghapus menu makanan.')
                return redirect('food_menu')

            menu_id = request.POST.get('menu_id')
            menu = get_object_or_404(FoodMenu, pk=menu_id)
            m_name = menu.name
            if menu.photo:
                try:
                    menu.photo.delete(save=False)
                except Exception:
                    pass
            menu.delete()
            try:
                ChangeStamp.bump('food')
            except Exception:
                pass

            messages.success(request, f"Menu makanan '{m_name}' berhasil dihapus.")
            return redirect('food_menu')

        # -------------------------------------------------------------
        # 4. ATUR / ATUR ULANG SAJIAN HARI INI (SET / RESET TODAY'S MEAL)
        # -------------------------------------------------------------
        elif action == 'set_today_menu':
            if not can_manage_food:
                messages.error(request, 'Anda tidak memiliki hak akses untuk mengatur sajian menu.')
                return redirect('food_menu')

            meal_time = request.POST.get('meal_time')
            if meal_time not in ['Pagi', 'Siang', 'Malam']:
                messages.error(request, 'Waktu makan tidak valid.')
                return redirect('food_menu')

            is_clear = request.POST.get('clear_session') == '1'
            menu_ids = [m for m in request.POST.getlist('menu_ids') if m]

            meal_labels = {'Pagi': 'Sarapan Pagi', 'Siang': 'Makan Siang', 'Malam': 'Makan Malam'}
            label = meal_labels.get(meal_time, meal_time)

            if is_clear or not menu_ids:
                TodayMenu.objects.filter(date=today, meal_time=meal_time).delete()
                try:
                    ChangeStamp.bump('food')
                except Exception:
                    pass
                messages.success(request, f"Sajian menu {label} untuk hari ini berhasil dikosongkan / diatur ulang.")
                return redirect('food_menu')

            tm, _ = TodayMenu.objects.get_or_create(
                date=today,
                meal_time=meal_time,
                defaults={'set_by': request.user}
            )
            tm.menus.set(menu_ids)
            tm.set_by = request.user
            tm.save()
            try:
                ChangeStamp.bump('food')
            except Exception:
                pass

            messages.success(request, f"Sajian menu {label} untuk hari ini berhasil diperbarui ({len(menu_ids)} hidangan disajikan)!")
            return redirect('food_menu')

        elif action == 'reset_today_menu':
            if not can_manage_food:
                messages.error(request, 'Anda tidak memiliki hak akses untuk mengatur sajian menu.')
                return redirect('food_menu')

            meal_time = request.POST.get('meal_time')
            if meal_time in ['Pagi', 'Siang', 'Malam']:
                TodayMenu.objects.filter(date=today, meal_time=meal_time).delete()
                try:
                    ChangeStamp.bump('food')
                except Exception:
                    pass
                meal_labels = {'Pagi': 'Sarapan Pagi', 'Siang': 'Makan Siang', 'Malam': 'Makan Malam'}
                label = meal_labels.get(meal_time, meal_time)
                messages.success(request, f"Sajian menu {label} berhasil dikosongkan / diatur ulang.")
            return redirect('food_menu')

    # Query menus
    if can_manage_food:
        all_menus = FoodMenu.objects.all().order_by('-id')
    else:
        all_menus = FoodMenu.objects.filter(is_active=True).order_by('name')

    active_menus = FoodMenu.objects.filter(is_active=True).order_by('name')

    today_menus_qs = TodayMenu.objects.filter(date=today).prefetch_related('menus')
    today_menus_dict = {tm.meal_time: tm for tm in today_menus_qs}

    today_sessions = [
        {
            'key': 'Pagi',
            'label': 'Sarapan Pagi',
            'icon': 'fa-solid fa-mug-hot',
            'badge_bg': 'bg-amber-100',
            'badge_text': 'text-amber-800',
            'border_color': 'border-amber-200',
            'time_range': '06:00 - 08:30 WIB',
            'entry': today_menus_dict.get('Pagi'),
        },
        {
            'key': 'Siang',
            'label': 'Makan Siang',
            'icon': 'fa-solid fa-utensils',
            'badge_bg': 'bg-emerald-100',
            'badge_text': 'text-emerald-800',
            'border_color': 'border-emerald-200',
            'time_range': '11:30 - 13:30 WIB',
            'entry': today_menus_dict.get('Siang'),
        },
        {
            'key': 'Malam',
            'label': 'Makan Malam',
            'icon': 'fa-solid fa-bowl-food',
            'badge_bg': 'bg-indigo-100',
            'badge_text': 'text-indigo-800',
            'border_color': 'border-indigo-200',
            'time_range': '18:00 - 20:00 WIB',
            'entry': today_menus_dict.get('Malam'),
        },
    ]

    active_count = active_menus.count()
    total_count = FoodMenu.objects.count()

    return render(request, 'food/menu_list.html', {
        'today': today,
        'today_sessions': today_sessions,
        'today_menus': today_menus_qs,
        'all_menus': all_menus,
        'active_menus': active_menus,
        'active_count': active_count,
        'total_count': total_count,
        'can_manage_food': can_manage_food,
        'can_edit_food': can_edit_food,
        'can_delete_food': can_delete_food,
    })


@login_required
def food_poll_view(request):
    """
    Polling Makanan Harian (F-MK-2).
    """
    from django.db.models import Count
    today = timezone.localdate()
    menus = list(FoodMenu.objects.filter(is_active=True))
    my_vote = MenuPoll.objects.filter(date=today, voter=request.user).select_related('menu').first()
    
    # Hitung perolehan suara hari ini dengan 1 query agregasi
    vote_map = dict(
        MenuPoll.objects.filter(date=today)
        .values_list('menu_id')
        .annotate(cnt=Count('id'))
    )
    poll_results = [{'menu': m, 'votes': vote_map.get(m.id, 0)} for m in menus]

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


def _handle_qris_update(request):
    """
    Handler untuk Admin / Penjual mengunggah atau mengganti QR Code Pembayaran (QRIS).
    """
    can_manage = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Penjual']
        or can_do(request.user, 'paid_food', 'edit')
    )
    if not can_manage:
        messages.error(request, "Anda tidak memiliki hak akses untuk mengubah QR Code pembayaran.")
        return False

    qris_file = request.FILES.get('qris_image')
    if not qris_file:
        messages.error(request, "Silakan pilih berkas gambar QR Code baru.")
        return False

    import os
    ext = os.path.splitext(qris_file.name)[1].lower()
    if ext not in ['.jpg', '.jpeg', '.png', '.webp', '.gif']:
        messages.error(request, "Format berkas tidak didukung. Harap gunakan gambar JPG, PNG, atau WEBP.")
        return False

    if qris_file.size > 10 * 1024 * 1024:
        messages.error(request, "Ukuran berkas QR Code maksimal 10 MB.")
        return False

    setting_obj = PaymentSetting.objects.first()
    if not setting_obj:
        setting_obj = PaymentSetting()

    if setting_obj.qris_image:
        try:
            setting_obj.qris_image.delete(save=False)
        except Exception:
            pass

    setting_obj.qris_image = qris_file
    setting_obj.is_qris_visible = request.POST.get('is_qris_visible') in ['1', 'on', 'true', True]
    setting_obj.save()

    try:
        ChangeStamp.bump('paid_food')
    except Exception:
        pass

    messages.success(request, "QR Code pembayaran berhasil diperbarui! Seluruh pembeli akan otomatis melihat QR Code baru ini saat melakukan pembayaran.")
    return True


@login_required
def paid_food_store_view(request):
    """
    Katalog Makanan Berbayar & Pemesanan (F-MK-4).
    Kategori: Makanan, Minuman, Snack, Oleh-Oleh (B11).
    Mendukung Tambah, Edit, Hapus menu makanan/minuman berbayar serta pencarian.
    """
    can_manage_paid = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Penjual', 'Petugas', 'Kitchen']
        or can_do(request.user, 'paid_food', 'add')
    )
    can_edit_paid = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Penjual', 'Petugas', 'Kitchen']
        or can_do(request.user, 'paid_food', 'edit')
    )
    can_delete_paid = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Penjual', 'Petugas', 'Kitchen']
        or can_do(request.user, 'paid_food', 'delete')
    )

    if request.method == 'POST':
        action = request.POST.get('action')

        # -------------------------------------------------------------
        # 1. TAMBAH MENU MAKANAN / MINUMAN (ADD)
        # -------------------------------------------------------------
        if action == 'add':
            if not can_manage_paid:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menambah produk.')
                return redirect('paid_food')

            name = request.POST.get('name', '').strip()
            if not name:
                messages.error(request, 'Nama produk wajib diisi.')
                return redirect('paid_food')

            category = request.POST.get('category', 'Makanan')
            if category not in ['Makanan', 'Minuman', 'Snack', 'Oleh-Oleh']:
                category = 'Makanan'

            try:
                price = int(request.POST.get('price', 0) or 0)
            except (ValueError, TypeError):
                price = 0

            description = request.POST.get('description', '').strip()
            is_available = request.POST.get('is_available') in ['1', 'on', 'true', True]
            if 'is_available' not in request.POST:
                is_available = True

            photo_file = request.FILES.get('photo')
            if photo_file:
                ext = photo_file.name.split('.')[-1].lower() if '.' in photo_file.name else ''
                if ext not in ['jpg', 'jpeg', 'png', 'webp', 'gif']:
                    messages.error(request, 'Format foto tidak didukung. Gunakan JPG, PNG, atau WEBP.')
                    return redirect('paid_food')
                if photo_file.size > 10 * 1024 * 1024:
                    messages.error(request, 'Ukuran foto maksimal 10 MB.')
                    return redirect('paid_food')

            PaidFoodItem.objects.create(
                name=name,
                category=category,
                price=price,
                description=description,
                photo=photo_file,
                owner=request.user,
                is_available=is_available
            )

            try:
                ChangeStamp.bump('paid_food')
            except Exception:
                pass

            messages.success(request, f"Produk '{name}' berhasil ditambahkan ke katalog makanan berbayar!")
            return redirect('paid_food')

        # -------------------------------------------------------------
        # 2. UBAH MENU MAKANAN / MINUMAN (EDIT)
        # -------------------------------------------------------------
        elif action == 'edit':
            if not can_edit_paid:
                messages.error(request, 'Anda tidak memiliki hak akses untuk mengubah produk.')
                return redirect('paid_food')

            item_id = request.POST.get('item_id')
            item = get_object_or_404(PaidFoodItem, pk=item_id)

            name = request.POST.get('name', '').strip()
            if not name:
                messages.error(request, 'Nama produk tidak boleh kosong.')
                return redirect('paid_food')

            category = request.POST.get('category', item.category)
            if category not in ['Makanan', 'Minuman', 'Snack', 'Oleh-Oleh']:
                category = item.category

            try:
                item.price = int(request.POST.get('price', item.price) or item.price)
            except (ValueError, TypeError):
                pass

            item.name = name
            item.category = category
            item.description = request.POST.get('description', '').strip()
            item.is_available = request.POST.get('is_available') in ['1', 'on', 'true', True]

            if request.POST.get('clear_photo') == '1':
                if item.photo:
                    try:
                        item.photo.delete(save=False)
                    except Exception:
                        pass
                item.photo = None

            photo_file = request.FILES.get('photo')
            if photo_file:
                ext = photo_file.name.split('.')[-1].lower() if '.' in photo_file.name else ''
                if ext not in ['jpg', 'jpeg', 'png', 'webp', 'gif']:
                    messages.error(request, 'Format foto tidak didukung. Gunakan JPG, PNG, atau WEBP.')
                    return redirect('paid_food')
                if photo_file.size > 10 * 1024 * 1024:
                    messages.error(request, 'Ukuran foto maksimal 10 MB.')
                    return redirect('paid_food')
                item.photo = photo_file

            item.save()

            try:
                ChangeStamp.bump('paid_food')
            except Exception:
                pass

            messages.success(request, f"Produk '{name}' berhasil diperbarui!")
            return redirect('paid_food')

        # -------------------------------------------------------------
        # 3. HAPUS MENU MAKANAN / MINUMAN (DELETE)
        # -------------------------------------------------------------
        elif action == 'delete':
            if not can_delete_paid:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menghapus produk.')
                return redirect('paid_food')

            item_id = request.POST.get('item_id')
            item = get_object_or_404(PaidFoodItem, pk=item_id)
            p_name = item.name

            try:
                if item.photo:
                    try:
                        item.photo.delete(save=False)
                    except Exception:
                        pass
                item.delete()
                messages.success(request, f"Produk '{p_name}' berhasil dihapus.")
            except Exception:
                item.is_available = False
                item.save()
                messages.warning(request, f"Produk '{p_name}' memiliki riwayat pesanan, statusnya diubah menjadi Tidak Tersedia.")

            try:
                ChangeStamp.bump('paid_food')
            except Exception:
                pass

            return redirect('paid_food')

        # -------------------------------------------------------------
        # 4. BUAT PESANAN (ORDER) - MULTI PESANAN & NO HP/WA
        # -------------------------------------------------------------
        elif action == 'update_qris':
            _handle_qris_update(request)
            return redirect('paid_food')

        elif action in ['order', 'multi_order']:
            buyer_phone = request.POST.get('buyer_phone', '').strip()
            room_info = request.POST.get('room_info', '').strip()

            if not buyer_phone:
                buyer_phone = (getattr(request.user, 'phone_wa', '') or '').strip()
            if not buyer_phone:
                buyer_phone = (request.user.full_name or request.user.username or '-').strip()

            if not room_info:
                messages.error(request, "Kamar / Lokasi pengantaran wajib diisi.")
                return redirect('paid_food')

            items_to_order = []  # list of (PaidFoodItem, qty)
            items_json = request.POST.get('items_json', '').strip()

            if items_json:
                try:
                    parsed_items = json.loads(items_json)
                    if isinstance(parsed_items, list):
                        for p in parsed_items:
                            item_id = p.get('id')
                            qty = int(p.get('qty', 1) or 1)
                            if qty > 0 and item_id:
                                food_item = PaidFoodItem.objects.filter(pk=item_id, is_available=True).first()
                                if food_item:
                                    items_to_order.append((food_item, qty))
                except Exception:
                    pass

            # Fallback jika single item dari form modal langsung
            if not items_to_order:
                item_id = request.POST.get('item_id')
                if item_id:
                    food_item = PaidFoodItem.objects.filter(pk=item_id, is_available=True).first()
                    if food_item:
                        try:
                            qty = max(1, int(request.POST.get('quantity', 1) or 1))
                        except (ValueError, TypeError):
                            qty = 1
                        items_to_order.append((food_item, qty))

            if not items_to_order:
                messages.error(request, "Keranjang pesanan kosong atau produk yang dipilih sedang tidak tersedia.")
                return redirect('paid_food')

            total_price = sum(item.price * qty for item, qty in items_to_order)

            order = PaidFoodOrder.objects.create(
                buyer=request.user,
                buyer_name=request.user.full_name or request.user.username,
                buyer_phone=buyer_phone,
                room_info=room_info,
                total_price=total_price,
                status=PaidFoodOrder.STATUS_MENUNGGU
            )

            for item, qty in items_to_order:
                subtotal = item.price * qty
                PaidFoodOrderLine.objects.create(
                    order=order,
                    item=item,
                    unit_price=item.price,
                    quantity=qty,
                    subtotal=subtotal
                )

            # Catat pesan otomatis di chat percakapan pesanan
            item_summary = ", ".join(f"{it.name} ({q}x)" for it, q in items_to_order)
            PaidFoodChat.objects.create(
                order=order,
                sender=request.user,
                message=(
                    f"Pesanan baru dibuat oleh {order.buyer_name} (No HP/WA: {buyer_phone}). "
                    f"Lokasi: {room_info}. Rincian: {item_summary}. "
                    "Menunggu konfirmasi ketersediaan dari Penjual/Admin/Kitchen."
                )
            )

            messages.success(
                request,
                f"Pesanan Anda berhasil dikirim (Kode: {order.order_code})! "
                "Pesanan saat ini menunggu konfirmasi dari Penjual/Kitchen terlebih dahulu. "
                "Tagihan dan scan barcode QRIS akan otomatis tampil setelah pesanan dikonfirmasi."
            )
            return redirect('paid_food_orders')

    category = request.GET.get('category')
    if can_manage_paid:
        items_qs = PaidFoodItem.objects.all().order_by('category', 'name')
    else:
        items_qs = PaidFoodItem.objects.filter(is_available=True).order_by('category', 'name')

    if category:
        items_qs = items_qs.filter(category=category)

    payment_setting = PaymentSetting.objects.first()
    total_count = items_qs.count()
    user_phone = getattr(request.user, 'phone_wa', '') or ''

    return render(request, 'food/paid_store.html', {
        'items': items_qs,
        'selected_category': category,
        'payment_setting': payment_setting,
        'total_count': total_count,
        'can_manage_paid': can_manage_paid,
        'can_edit_paid': can_edit_paid,
        'can_delete_paid': can_delete_paid,
        'user_phone': user_phone,
        'public_food_url': request.build_absolute_uri('/pesan-makanan/'),
    })


@login_required
def paid_food_orders_view(request):
    """
    Daftar Pesanan Makanan Berbayar & Chat Penjual/Pembeli (F-MK-4).
    Mendukung alur konfirmasi penjual/admin, rekomendasi kitchen jika makanan habis,
    konfirmasi/pembatalan oleh pemesan, serta pembayaran via tagihan & barcode/QRIS.
    """
    can_manage_orders = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Penjual', 'Kitchen', 'Petugas']
        or (getattr(request.user, 'role', '') == 'CS' and can_do(request.user, 'tbl_paid_food_orders', 'edit'))
    )

    if request.method == 'POST':
        action = request.POST.get('action')

        # 0. Unggah / Ganti QR Code Pembayaran oleh Admin / Penjual
        if action == 'update_qris':
            _handle_qris_update(request)
            return redirect('paid_food_orders')

        order_id = request.POST.get('order_id')
        order = get_object_or_404(PaidFoodOrder, pk=order_id)

        # 1. Konfirmasi Pesanan oleh Penjual / Admin / Kitchen
        if action == 'confirm_order':
            if not can_manage_orders:
                messages.error(request, "Anda tidak memiliki hak akses untuk mengonfirmasi pesanan ini.")
                return redirect('paid_food_orders')

            order.status = PaidFoodOrder.STATUS_DIKONFIRMASI
            order.save()

            PaidFoodChat.objects.create(
                order=order,
                sender=request.user,
                message="Pesanan telah dikonfirmasi oleh Penjual/Kitchen. Rincian tagihan dan scan barcode QRIS telah dibuka. Silakan lakukan pembayaran."
            )
            messages.success(request, f"Pesanan {order.order_code} berhasil dikonfirmasi! Tagihan & scan barcode QRIS kini dapat diakses pemesan.")
            return redirect('paid_food_orders')

        # 2. Kirim Rekomendasi Makanan Tersedia jika Pesanan Habis (oleh Kitchen/Penjual)
        elif action == 'send_recommendation':
            if not can_manage_orders:
                messages.error(request, "Anda tidak memiliki hak akses untuk mengirim rekomendasi pesanan.")
                return redirect('paid_food_orders')

            recommendation_note = request.POST.get('recommendation_note', '').strip()
            if not recommendation_note:
                recommendation_note = "Mohon maaf, menu yang Anda pesan saat ini sedang habis. Silakan pilih menu rekomendasi yang tersedia."

            order.recommendation_note = recommendation_note
            order.status = PaidFoodOrder.STATUS_REKOMENDASI
            order.save()

            PaidFoodChat.objects.create(
                order=order,
                sender=request.user,
                message=f"[PEMBERITAHUAN KITCHEN]: Mohon maaf, menu pesanan sedang habis. Rekomendasi makanan yang tersedia: {recommendation_note}. Silakan konfirmasi atau batalkan pesanan Anda."
            )
            messages.warning(request, f"Pemberitahuan menu habis dan rekomendasi makanan telah dikirim ke pemesan ({order.buyer_name}).")
            return redirect('paid_food_orders')

        # 3. Konfirmasi Pesanan oleh Pemesan (setelah rekomendasi atau siap bayar)
        elif action == 'buyer_confirm':
            if order.buyer != request.user and not can_manage_orders:
                messages.error(request, "Anda tidak memiliki hak akses untuk mengonfirmasi pesanan ini.")
                return redirect('paid_food_orders')

            order.status = PaidFoodOrder.STATUS_DIKONFIRMASI
            order.save()

            PaidFoodChat.objects.create(
                order=order,
                sender=request.user,
                message=f"Pemesan ({request.user.full_name or request.user.username}) telah mengonfirmasi dan melanjutkan pesanan. Rincian tagihan & barcode scan siap dibayar."
            )
            messages.success(request, f"Pesanan {order.order_code} berhasil Anda konfirmasi! Silakan buka Tagihan & Scan Barcode untuk pembayaran.")
            return redirect('paid_food_orders')

        # 4. Batalkan Pesanan (oleh Pemesan atau Penjual)
        elif action == 'cancel_order':
            if order.buyer != request.user and not can_manage_orders:
                messages.error(request, "Anda tidak memiliki hak akses untuk membatalkan pesanan ini.")
                return redirect('paid_food_orders')

            reason = request.POST.get('cancel_reason', '').strip()
            order.status = PaidFoodOrder.STATUS_BATAL
            order.save()

            cancel_by = "Pemesan" if order.buyer == request.user else "Penjual/Kitchen"
            PaidFoodChat.objects.create(
                order=order,
                sender=request.user,
                message=f"Pesanan dibatalkan oleh {cancel_by} ({request.user.full_name or request.user.username}). {('Catatan: ' + reason) if reason else ''}"
            )
            messages.info(request, f"Pesanan {order.order_code} telah dibatalkan.")
            return redirect('paid_food_orders')

        # 5. Unggah Bukti Pembayaran QRIS oleh Pemesan
        elif action == 'upload_payment_proof':
            if order.buyer != request.user and not can_manage_orders:
                messages.error(request, "Anda tidak memiliki hak akses untuk mengunggah bukti pembayaran.")
                return redirect('paid_food_orders')

            if order.status not in [
                PaidFoodOrder.STATUS_DIKONFIRMASI,
                PaidFoodOrder.STATUS_DIPROSES,
                PaidFoodOrder.STATUS_SIAP,
                PaidFoodOrder.STATUS_SELESAI
            ]:
                messages.error(request, "Bukti pembayaran hanya dapat diunggah setelah pesanan dikonfirmasi.")
                return redirect('paid_food_orders')

            proof_file = request.FILES.get('payment_proof')
            if proof_file:
                order.payment_proof = proof_file
                if order.status == PaidFoodOrder.STATUS_DIKONFIRMASI:
                    order.status = PaidFoodOrder.STATUS_DIPROSES
                order.save()

                PaidFoodChat.objects.create(
                    order=order,
                    sender=request.user,
                    message=f"Bukti pembayaran QRIS telah diunggah oleh {request.user.full_name or request.user.username}. Menunggu verifikasi dapur/penjual."
                )
                messages.success(request, f"Bukti pembayaran untuk pesanan {order.order_code} berhasil diunggah! Penjual/Kitchen akan memverifikasi.")
            else:
                messages.error(request, "Pilih berkas foto bukti pembayaran terlebih dahulu.")

            return redirect('paid_food_orders')

        # 6. Pembaruan Status Pemrosesan (Diproses -> Siap Diambil/Diantar -> Selesai)
        elif action == 'update_status':
            if not can_manage_orders:
                messages.error(request, "Anda tidak memiliki hak akses untuk mengubah status pesanan.")
                return redirect('paid_food_orders')

            new_status = request.POST.get('status')
            valid_statuses = [
                PaidFoodOrder.STATUS_DIPROSES,
                PaidFoodOrder.STATUS_SIAP,
                PaidFoodOrder.STATUS_SELESAI
            ]
            if new_status in valid_statuses:
                order.status = new_status
                order.save()

                PaidFoodChat.objects.create(
                    order=order,
                    sender=request.user,
                    message=f"Status pesanan diperbarui menjadi: '{order.status}' oleh {request.user.full_name or request.user.username}."
                )
                messages.success(request, f"Status pesanan {order.order_code} berhasil diubah menjadi '{order.status}'.")
            else:
                messages.error(request, "Status pesanan tidak valid.")

            return redirect('paid_food_orders')

    if can_manage_orders:
        orders = PaidFoodOrder.objects.all().prefetch_related('items__item', 'chats__sender').order_by('-created_at')
    else:
        orders = PaidFoodOrder.objects.filter(buyer=request.user).prefetch_related('items__item', 'chats__sender').order_by('-created_at')

    payment_setting = PaymentSetting.objects.first()
    available_items = PaidFoodItem.objects.filter(is_available=True).order_by('category', 'name')
    user_phone = getattr(request.user, 'phone_wa', '') or ''

    return render(request, 'food/paid_orders.html', {
        'orders': orders,
        'payment_setting': payment_setting,
        'available_items': available_items,
        'can_manage_orders': can_manage_orders,
        'user_phone': user_phone,
        'public_food_url': request.build_absolute_uri('/pesan-makanan/'),
    })


def _is_qc_admin(user):
    return bool(
        user
        and user.is_authenticated
        and (user.is_superuser or str(getattr(user, 'role', '')).strip().lower() == 'admin')
    )


def _require_qc_admin(request):
    if not _is_qc_admin(request.user):
        return HttpResponseForbidden(
            "Akses ditolak. Hanya Admin yang dapat mengelola kategori, poin inspeksi, dan standar kualitas QC."
        )
    return None


def _qc_redirect_url(request):
    tanggal = (request.POST.get('tanggal') or request.GET.get('tanggal') or '').strip()
    sesi = (request.POST.get('sesi') or request.GET.get('sesi') or '').strip()
    params = []
    if tanggal:
        try:
            datetime.strptime(tanggal, '%Y-%m-%d')
            params.append(f"tanggal={tanggal}")
        except ValueError:
            pass
    if sesi in ('Pagi', 'Siang', 'Sore'):
        params.append(f"sesi={sesi}")
    if params:
        return f"/makanan/qc/?{'&'.join(params)}"
    return "/makanan/qc/"


@login_required
def food_qc_view(request):
    """
    Quality Control (QC) Permakanan Peserta Diklat:
    - 3 Sesi dalam 1 hari: Pagi, Siang, Sore
    - Ceklist poin standar kualitas makanan (dinamis dikelola Admin)
    - Default ceklist bernilai L (Lolos) semua
    - Nama petugas QC terisi otomatis sesuai nama akun yang login
    - Tanda tangan digital langsung / unggah tanda tangan
    - Foto dokumentasi 1 & 2
    - Berkas PDF otomatis tersimpan pada saat simpan perubahan
    """
    if not can_view(request.user, 'food_qc'):
        messages.error(request, 'Anda tidak memiliki hak akses ke menu QC Permakanan.')
        return redirect('dashboard')

    ensure_default_qc_items()
    today = timezone.localdate()

    # 1. Parameter tanggal & sesi
    date_param = request.GET.get('tanggal')
    if date_param:
        try:
            selected_date = datetime.strptime(date_param, '%Y-%m-%d').date()
        except ValueError:
            selected_date = today
    else:
        selected_date = today

    # Tentukan default sesi berdasarkan waktu lokal jika tidak dispesifikasikan
    current_hour = timezone.localtime().hour
    if current_hour < 10:
        default_sesi = 'Pagi'
    elif current_hour < 15:
        default_sesi = 'Siang'
    else:
        default_sesi = 'Sore'

    selected_sesi = request.GET.get('sesi', default_sesi)
    if selected_sesi not in ['Pagi', 'Siang', 'Sore']:
        selected_sesi = 'Pagi'

    # Ambil data inspeksi untuk tanggal dan sesi yang dipilih jika sudah ada
    inspection = FoodQCInspection.objects.filter(date=selected_date, meal_time=selected_sesi).first()

    # Otomatis saran menu dari TodayMenu jika menu_name masih kosong
    suggested_menu = ""
    if not inspection or not inspection.menu_name:
        meal_map = {'Pagi': 'Pagi', 'Siang': 'Siang', 'Sore': 'Malam'}
        tm = TodayMenu.objects.filter(date=selected_date, meal_time=meal_map.get(selected_sesi, selected_sesi)).first()
        if tm and tm.menus.exists():
            suggested_menu = ", ".join(m.name for m in tm.menus.all())

    # Ambil tanda tangan terakhir petugas jika ada
    last_sig = ""
    if not inspection or not inspection.signature_data:
        last_qc = FoodQCInspection.objects.filter(inspector=request.user).exclude(signature_data='').order_by('-date').first()
        if last_qc and last_qc.signature_data:
            last_sig = last_qc.signature_data
        else:
            try:
                from workorders.models import LaporPAReport
                last_pa = LaporPAReport.objects.filter(officer=request.user).exclude(officer_signature='').order_by('-report_date').first()
                if last_pa and last_pa.officer_signature:
                    last_sig = last_pa.officer_signature
            except Exception:
                pass

    if request.method == 'POST':
        qc_setting = FoodQCSetting.get_settings()
        is_qc_admin_post = _is_qc_admin(request.user)
        post_date_str = request.POST.get('date')
        try:
            post_date = datetime.strptime(post_date_str, '%Y-%m-%d').date() if post_date_str else selected_date
        except ValueError:
            post_date = selected_date

        post_sesi = request.POST.get('meal_time', selected_sesi)
        if post_sesi not in ['Pagi', 'Siang', 'Sore']:
            post_sesi = 'Pagi'

        post_time_str = request.POST.get('inspection_time')
        try:
            post_time = datetime.strptime(post_time_str, '%H:%M').time() if post_time_str else timezone.localtime().time()
        except ValueError:
            post_time = timezone.localtime().time()

        posted_inspector_name = (request.POST.get('inspector_name') or '').strip() if is_qc_admin_post else ''
        resolved_inspector_name = (
            posted_inspector_name
            or (qc_setting.inspector_default_name or '').strip()
            or (request.user.full_name or request.user.username).strip()
        )

        # Ambil atau buat objek FoodQCInspection
        inspection_obj, _ = FoodQCInspection.objects.get_or_create(
            date=post_date,
            meal_time=post_sesi,
            defaults={
                'inspector': request.user,
                'inspector_name': resolved_inspector_name,
                'inspection_time': post_time,
            }
        )

        inspection_obj.inspection_time = post_time
        inspection_obj.menu_name = request.POST.get('menu_name', '').strip()
        try:
            inspection_obj.sample_count = int(request.POST.get('sample_count', 1))
        except ValueError:
            inspection_obj.sample_count = 1

        inspection_obj.inspector = request.user
        inspection_obj.inspector_name = resolved_inspector_name

        # Update checklist items secara dinamis (sekaligus sinkronisasi field legacy)
        apply_qc_checklist_post(inspection_obj, request.POST)

        # Foto Dokumentasi (Kamera Langsung / File Lokal Terkompresi)
        _apply_qc_photo_slot(inspection_obj, 1, request, post_date, post_sesi)
        _apply_qc_photo_slot(inspection_obj, 2, request, post_date, post_sesi)

        # Tanda Tangan
        sig_post = request.POST.get('signature_data', '').strip()
        if sig_post:
            inspection_obj.signature_data = sig_post
        elif request.POST.get('clear_signature') == '1':
            inspection_obj.signature_data = ''

        inspection_obj.save()

        # Otomatis buat dan simpan berkas PDF
        try:
            save_food_qc_pdf_file(inspection_obj)
        except Exception as e:
            print("Gagal generate PDF QC:", e)

        messages.success(request, f"Inspeksi QC Permakanan sesi {post_sesi} ({post_date.strftime('%d/%m/%Y')}) berhasil disimpan dan berkas PDF otomatis tersimpan!")
        return redirect(f"/makanan/qc/?tanggal={post_date.strftime('%Y-%m-%d')}&sesi={post_sesi}")

    # Ambil status ke-3 sesi untuk tanggal yang dipilih
    daily_sessions = {}
    for s in ['Pagi', 'Siang', 'Sore']:
        s_obj = FoodQCInspection.objects.filter(date=selected_date, meal_time=s).first()
        daily_sessions[s] = s_obj

    # Riwayat arsip QC terbaru (20 data terakhir)
    recent_inspections = FoodQCInspection.objects.all().order_by('-date', 'meal_time')[:20]

    structured_categories = build_structured_qc_items(inspection)
    is_qc_admin = _is_qc_admin(request.user)
    qc_setting = FoodQCSetting.get_settings()
    display_inspector_name = (
        (inspection.inspector_name if inspection else '').strip()
        or (qc_setting.inspector_default_name or '').strip()
        or (request.user.full_name or request.user.username).strip()
    )

    now_time = timezone.localtime().strftime('%H:%M')

    return render(request, 'food/qc_form.html', {
        'today': today,
        'now_time': now_time,
        'selected_date': selected_date,
        'selected_sesi': selected_sesi,
        'inspection': inspection,
        'suggested_menu': suggested_menu,
        'last_sig': last_sig,
        'daily_sessions': daily_sessions,
        'recent_inspections': recent_inspections,
        'structured_categories': structured_categories,
        'is_qc_admin': is_qc_admin,
        'qc_setting': qc_setting,
        'display_inspector_name': display_inspector_name,
    })


@login_required
def food_qc_signature_setting_update(request):
    """Kelola kolom TTD dan Nama di bawah TTD pada QC Permakanan (khusus Super Admin)."""
    forbidden = _require_qc_admin(request)
    if forbidden:
        return forbidden

    if request.method == 'POST':
        def _flag(name):
            return str(request.POST.get(name, '')).strip().lower() in ('1', 'true', 'yes', 'on')

        setting = FoodQCSetting.get_settings()
        setting.show_kanit_block = _flag('show_kanit_block')
        setting.kanit_prefix = (request.POST.get('kanit_prefix') or '').strip()[:100]
        setting.kanit_title = (request.POST.get('kanit_title') or '').strip()[:150] or 'Kepala Unit Asrama'
        setting.kanit_name = (request.POST.get('kanit_name') or '').strip()[:150] or 'ADE SUGANDI'
        setting.kanit_nip = (request.POST.get('kanit_nip') or '').strip()[:80]

        setting.show_inspector_block = _flag('show_inspector_block')
        setting.inspector_title = (request.POST.get('inspector_title') or '').strip()[:150] or 'Petugas Quality Control'
        setting.inspector_default_name = (request.POST.get('inspector_default_name') or '').strip()[:150]

        clear_sig = _flag('clear_kanit_signature')
        reset_default = _flag('reset_default_kanit_signature')
        uploaded_sig = request.FILES.get('kanit_signature_image')
        sig_data = (request.POST.get('kanit_signature_data') or '').strip()

        if clear_sig:
            setting.kanit_signature_image = None
            setting.kanit_signature_data = ''
            setting.use_default_kanit_signature = False
        elif reset_default:
            setting.kanit_signature_image = None
            setting.kanit_signature_data = ''
            setting.use_default_kanit_signature = True
        elif uploaded_sig:
            setting.kanit_signature_image = uploaded_sig
            setting.kanit_signature_data = ''
            setting.use_default_kanit_signature = False
        elif sig_data.startswith('data:image'):
            setting.kanit_signature_image = None
            setting.kanit_signature_data = sig_data
            setting.use_default_kanit_signature = False

        setting.save()
        messages.success(
            request,
            f"Pengaturan kolom TTD & Nama QC Permakanan ({setting.kanit_title} — {setting.kanit_name}) berhasil disimpan!"
        )
    return redirect(_qc_redirect_url(request))


@login_required
def food_qc_category_create(request):
    """Tambah kategori inspeksi QC Permakanan (khusus Admin)."""
    forbidden = _require_qc_admin(request)
    if forbidden:
        return forbidden
    if request.method == 'POST':
        ensure_default_qc_items()
        name = (request.POST.get('name') or '').strip()
        if not name:
            messages.error(request, 'Nama kategori inspeksi wajib diisi.')
            return redirect(_qc_redirect_url(request))
        raw_order = (request.POST.get('order') or '').strip()
        order_val = None
        if raw_order:
            try:
                order_val = max(0, int(raw_order))
            except ValueError:
                order_val = None
        if order_val is None:
            max_order = FoodQCCategory.objects.filter(is_active=True).aggregate(m=Max('order'))['m'] or 0
            order_val = max_order + 10
        FoodQCCategory.objects.create(name=name, order=order_val, is_active=True)
        messages.success(request, f'Kategori "{name}" berhasil ditambahkan.')
    return redirect(_qc_redirect_url(request))


@login_required
def food_qc_category_update(request, pk):
    """Ubah kategori inspeksi QC Permakanan (khusus Admin)."""
    forbidden = _require_qc_admin(request)
    if forbidden:
        return forbidden
    category = get_object_or_404(FoodQCCategory, pk=pk)
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        if not name:
            messages.error(request, 'Nama kategori inspeksi tidak boleh kosong.')
            return redirect(_qc_redirect_url(request))
        category.name = name
        raw_order = (request.POST.get('order') or '').strip()
        if raw_order:
            try:
                category.order = max(0, int(raw_order))
            except ValueError:
                pass
        category.save()
        messages.success(request, f'Kategori "{category.name}" berhasil diperbarui.')
    return redirect(_qc_redirect_url(request))


@login_required
def food_qc_category_delete(request, pk):
    """Hapus kategori inspeksi QC Permakanan beserta seluruh poinnya (khusus Admin)."""
    forbidden = _require_qc_admin(request)
    if forbidden:
        return forbidden
    category = get_object_or_404(FoodQCCategory, pk=pk)
    if request.method == 'POST':
        ensure_default_qc_items()
        name = category.name
        category.delete()
        messages.success(request, f'Kategori "{name}" berhasil dihapus.')
    return redirect(_qc_redirect_url(request))


@login_required
def food_qc_category_reorder(request, pk):
    """Ubah urutan tampil kategori inspeksi QC Permakanan (khusus Admin)."""
    forbidden = _require_qc_admin(request)
    if forbidden:
        return forbidden
    category = get_object_or_404(FoodQCCategory, pk=pk)
    if request.method == 'POST':
        direction = (request.POST.get('direction') or '').strip().lower()
        categories = list(FoodQCCategory.objects.filter(is_active=True).order_by('order', 'id'))
        for idx, c in enumerate(categories):
            new_order = (idx + 1) * 10
            if c.order != new_order:
                c.order = new_order
                c.save(update_fields=['order'])
        try:
            pos = next(i for i, c in enumerate(categories) if c.id == category.id)
        except StopIteration:
            pos = -1
        if pos != -1:
            if direction == 'up' and pos > 0:
                prev_c = categories[pos - 1]
                categories[pos].order, prev_c.order = prev_c.order, categories[pos].order
                categories[pos].save(update_fields=['order'])
                prev_c.save(update_fields=['order'])
            elif direction == 'down' and pos < len(categories) - 1:
                next_c = categories[pos + 1]
                categories[pos].order, next_c.order = next_c.order, categories[pos].order
                categories[pos].save(update_fields=['order'])
                next_c.save(update_fields=['order'])
    return redirect(_qc_redirect_url(request))


@login_required
def food_qc_item_create(request):
    """Tambah poin inspeksi & standar kualitas (target) QC Permakanan (khusus Admin)."""
    forbidden = _require_qc_admin(request)
    if forbidden:
        return forbidden
    if request.method == 'POST':
        ensure_default_qc_items()
        category = get_object_or_404(FoodQCCategory, pk=request.POST.get('category_id'), is_active=True)
        name = (request.POST.get('name') or '').strip()
        target = (request.POST.get('target') or '').strip()
        if not name or not target:
            messages.error(request, 'Nama poin inspeksi dan standar kualitas (target) wajib diisi.')
            return redirect(_qc_redirect_url(request))
        raw_order = (request.POST.get('order') or '').strip()
        order_val = None
        if raw_order:
            try:
                order_val = max(0, int(raw_order))
            except ValueError:
                order_val = None
        if order_val is None:
            max_order = FoodQCItem.objects.filter(category=category, is_active=True).aggregate(m=Max('order'))['m'] or 0
            order_val = max_order + 10
        FoodQCItem.objects.create(
            category=category,
            name=name,
            target=target,
            order=order_val,
            is_active=True,
        )
        messages.success(request, f'Poin inspeksi "{name}" berhasil ditambahkan ke kategori "{category.name}".')
    return redirect(_qc_redirect_url(request))


@login_required
def food_qc_item_update(request, pk):
    """Ubah poin inspeksi & standar kualitas (target) QC Permakanan (khusus Admin)."""
    forbidden = _require_qc_admin(request)
    if forbidden:
        return forbidden
    item = get_object_or_404(FoodQCItem, pk=pk)
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        target = (request.POST.get('target') or '').strip()
        if not name or not target:
            messages.error(request, 'Nama poin inspeksi dan standar kualitas (target) tidak boleh kosong.')
            return redirect(_qc_redirect_url(request))
        category_id = request.POST.get('category_id')
        if category_id:
            category = get_object_or_404(FoodQCCategory, pk=category_id, is_active=True)
            item.category = category
        item.name = name
        item.target = target
        raw_order = (request.POST.get('order') or '').strip()
        if raw_order:
            try:
                item.order = max(0, int(raw_order))
            except ValueError:
                pass
        item.save()
        messages.success(request, f'Poin inspeksi "{item.name}" berhasil diperbarui.')
    return redirect(_qc_redirect_url(request))


@login_required
def food_qc_item_delete(request, pk):
    """Hapus poin inspeksi QC Permakanan (khusus Admin)."""
    forbidden = _require_qc_admin(request)
    if forbidden:
        return forbidden
    item = get_object_or_404(FoodQCItem, pk=pk)
    if request.method == 'POST':
        ensure_default_qc_items()
        name = item.name
        item.delete()
        messages.success(request, f'Poin inspeksi "{name}" berhasil dihapus.')
    return redirect(_qc_redirect_url(request))


@login_required
def food_qc_item_reorder(request, pk):
    """Ubah urutan tampil poin inspeksi di dalam kategorinya (khusus Admin)."""
    forbidden = _require_qc_admin(request)
    if forbidden:
        return forbidden
    item = get_object_or_404(FoodQCItem, pk=pk)
    if request.method == 'POST':
        direction = (request.POST.get('direction') or '').strip().lower()
        items = list(FoodQCItem.objects.filter(category=item.category, is_active=True).order_by('order', 'id'))
        for idx, it in enumerate(items):
            new_order = (idx + 1) * 10
            if it.order != new_order:
                it.order = new_order
                it.save(update_fields=['order'])
        try:
            pos = next(i for i, it in enumerate(items) if it.id == item.id)
        except StopIteration:
            pos = -1
        if pos != -1:
            if direction == 'up' and pos > 0:
                prev_it = items[pos - 1]
                items[pos].order, prev_it.order = prev_it.order, items[pos].order
                items[pos].save(update_fields=['order'])
                prev_it.save(update_fields=['order'])
            elif direction == 'down' and pos < len(items) - 1:
                next_it = items[pos + 1]
                items[pos].order, next_it.order = next_it.order, items[pos].order
                items[pos].save(update_fields=['order'])
                next_it.save(update_fields=['order'])
    return redirect(_qc_redirect_url(request))


@login_required
def food_qc_pdf_view(request, pk):
    """Unduh / Lihat Berkas PDF QC Permakanan."""
    inspection = get_object_or_404(FoodQCInspection, pk=pk)

    # Selalu pastikan file PDF diperbarui dengan data terbaru
    save_food_qc_pdf_file(inspection)

    try:
        inspection.pdf_file.open('rb')
        response = FileResponse(inspection.pdf_file, content_type='application/pdf')
        filename = f"QC_{inspection.meal_time}_{inspection.date.strftime('%Y%m%d')}.pdf"
        response['Content-Disposition'] = f'inline; filename="{filename}"'
        return response
    except Exception:
        pdf_bytes = generate_food_qc_pdf_bytes(inspection)
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        filename = f"QC_{inspection.meal_time}_{inspection.date.strftime('%Y%m%d')}.pdf"
        response['Content-Disposition'] = f'inline; filename="{filename}"'
        return response


def public_paid_food_qr_image_view(request):
    """
    Endpoint gambar PNG QR Code untuk pemesanan makanan berbayar publik (/makanan/public-qr.png).
    Mendukung parameter ?download=1 untuk mengunduh berkas gambar langsung.
    """
    from bookings.qr_generator import generate_qr_png_bytes
    public_url = request.build_absolute_uri('/pesan-makanan/')
    png_bytes = generate_qr_png_bytes(public_url, box_size=8, border=4)
    response = HttpResponse(png_bytes, content_type='image/png')
    if request.GET.get('download') == '1':
        response['Content-Disposition'] = 'attachment; filename="QR_Pesan_Makanan_SADEWA.png"'
    return response


def public_paid_food_store_view(request):
    """
    Katalog & Formulir Publik Pemesanan Makanan Berbayar Asrama BP3 Curug (/pesan-makanan/).
    Dapat diakses oleh publik, peserta diklat, maupun tamu tanpa perlu login.
    """
    if request.method == 'POST':
        action = request.POST.get('action', 'order')

        if action in ['order', 'multi_order']:
            buyer_name = request.POST.get('buyer_name', '').strip()
            buyer_phone = request.POST.get('buyer_phone', '').strip()
            room_info = request.POST.get('room_info', '').strip()

            if not buyer_name:
                buyer_name = (request.user.full_name or request.user.username) if request.user.is_authenticated else ''
            if not buyer_name:
                messages.error(request, "Nama pemesan wajib diisi.")
                return redirect('public_paid_food')

            if not buyer_phone:
                buyer_phone = (getattr(request.user, 'phone_wa', '') or '').strip() if request.user.is_authenticated else ''
            if not buyer_phone:
                messages.error(request, "Nomor HP / WhatsApp pemesan wajib diisi untuk konfirmasi pesanan.")
                return redirect('public_paid_food')

            if not room_info:
                messages.error(request, "Kamar / Meja / Lokasi pengantaran wajib diisi.")
                return redirect('public_paid_food')

            items_to_order = []
            items_json = request.POST.get('items_json', '').strip()

            if items_json:
                try:
                    parsed_items = json.loads(items_json)
                    if isinstance(parsed_items, list):
                        for p in parsed_items:
                            item_id = p.get('id')
                            qty = int(p.get('qty', 1) or 1)
                            if qty > 0 and item_id:
                                food_item = PaidFoodItem.objects.filter(pk=item_id, is_available=True).first()
                                if food_item:
                                    items_to_order.append((food_item, qty))
                except Exception:
                    pass

            if not items_to_order:
                item_id = request.POST.get('item_id')
                if item_id:
                    food_item = PaidFoodItem.objects.filter(pk=item_id, is_available=True).first()
                    if food_item:
                        try:
                            qty = max(1, int(request.POST.get('quantity', 1) or 1))
                        except (ValueError, TypeError):
                            qty = 1
                        items_to_order.append((food_item, qty))

            if not items_to_order:
                messages.error(request, "Keranjang pesanan kosong atau produk yang dipilih sedang tidak tersedia.")
                return redirect('public_paid_food')

            total_price = sum(item.price * qty for item, qty in items_to_order)

            order = PaidFoodOrder.objects.create(
                buyer=request.user if request.user.is_authenticated else None,
                buyer_name=buyer_name,
                buyer_phone=buyer_phone,
                room_info=room_info,
                total_price=total_price,
                status=PaidFoodOrder.STATUS_MENUNGGU
            )

            for item, qty in items_to_order:
                subtotal = item.price * qty
                PaidFoodOrderLine.objects.create(
                    order=order,
                    item=item,
                    unit_price=item.price,
                    quantity=qty,
                    subtotal=subtotal
                )

            item_summary = ", ".join(f"{it.name} ({q}x)" for it, q in items_to_order)
            PaidFoodChat.objects.create(
                order=order,
                sender=request.user if request.user.is_authenticated else None,
                sender_name=buyer_name,
                message=(
                    f"Pesanan baru dibuat oleh {buyer_name} (No HP/WA: {buyer_phone}). "
                    f"Lokasi: {room_info}. Rincian pesanan: {item_summary}. "
                    "Menunggu konfirmasi ketersediaan dari Penjual/Admin/Kitchen."
                )
            )

            messages.success(
                request,
                f"Pesanan Anda berhasil dikirim (Kode: {order.order_code})! "
                "Pesanan saat ini menunggu konfirmasi ketersediaan dari Penjual/Kitchen terlebih dahulu. "
                "Tagihan dan barcode QRIS akan otomatis tampil setelah pesanan dikonfirmasi."
            )
            return redirect('public_paid_food_order_detail', order_code=order.order_code)

    category = request.GET.get('category')
    items_qs = PaidFoodItem.objects.filter(is_available=True).order_by('category', 'name')
    if category:
        items_qs = items_qs.filter(category=category)

    payment_setting = PaymentSetting.objects.first()
    user_name = (request.user.full_name or request.user.username) if request.user.is_authenticated else ''
    user_phone = getattr(request.user, 'phone_wa', '') if request.user.is_authenticated else ''

    return render(request, 'food/public_store.html', {
        'items': items_qs,
        'selected_category': category,
        'payment_setting': payment_setting,
        'total_count': items_qs.count(),
        'user_name': user_name,
        'user_phone': user_phone,
    })


def public_paid_food_order_detail_view(request, order_code):
    """
    Halaman Publik Detail & Lacak Status Pesanan Makanan (/pesan-makanan/pesanan/<order_code>/).
    Menampilkan status konfirmasi, tagihan resmi, barcode/QRIS setelah dikonfirmasi,
    rekomendasi makanan kitchen, dan koordinasi chat langsung.
    """
    order = get_object_or_404(PaidFoodOrder.objects.prefetch_related('items__item', 'chats__sender'), order_code=order_code)

    if request.method == 'POST':
        action = request.POST.get('action')

        # Pembeli mengonfirmasi rekomendasi menu
        if action == 'buyer_confirm':
            order.status = PaidFoodOrder.STATUS_DIKONFIRMASI
            order.save()
            PaidFoodChat.objects.create(
                order=order,
                sender=request.user if request.user.is_authenticated else None,
                sender_name=order.buyer_name,
                message=f"Pemesan ({order.buyer_name}) telah mengonfirmasi dan melanjutkan pesanan. Rincian tagihan & barcode QRIS siap dibayar."
            )
            messages.success(request, "Pesanan berhasil dikonfirmasi! Silakan lakukan pembayaran melalui Scan Barcode/QRIS di bawah ini.")
            return redirect('public_paid_food_order_detail', order_code=order.order_code)

        # Pembeli membatalkan pesanan
        elif action == 'cancel_order':
            reason = request.POST.get('cancel_reason', '').strip()
            order.status = PaidFoodOrder.STATUS_BATAL
            order.save()
            PaidFoodChat.objects.create(
                order=order,
                sender=request.user if request.user.is_authenticated else None,
                sender_name=order.buyer_name,
                message=f"Pesanan dibatalkan oleh pemesan ({order.buyer_name}). {('Catatan: ' + reason) if reason else ''}"
            )
            messages.info(request, f"Pesanan {order.order_code} telah dibatalkan.")
            return redirect('public_paid_food_order_detail', order_code=order.order_code)

        # Pembeli mengunggah bukti bayar QRIS
        elif action == 'upload_payment_proof':
            if order.status not in [
                PaidFoodOrder.STATUS_DIKONFIRMASI,
                PaidFoodOrder.STATUS_DIPROSES,
                PaidFoodOrder.STATUS_SIAP,
                PaidFoodOrder.STATUS_SELESAI
            ]:
                messages.error(request, "Bukti pembayaran hanya dapat diunggah setelah pesanan dikonfirmasi.")
                return redirect('public_paid_food_order_detail', order_code=order.order_code)

            proof_file = request.FILES.get('payment_proof')
            if proof_file:
                order.payment_proof = proof_file
                if order.status == PaidFoodOrder.STATUS_DIKONFIRMASI:
                    order.status = PaidFoodOrder.STATUS_DIPROSES
                order.save()

                PaidFoodChat.objects.create(
                    order=order,
                    sender=request.user if request.user.is_authenticated else None,
                    sender_name=order.buyer_name,
                    message=f"Bukti transfer/QRIS telah diunggah oleh {order.buyer_name}. Menunggu verifikasi dapur/penjual."
                )
                messages.success(request, "Bukti pembayaran berhasil diunggah! Pihak dapur/penjual akan segera memverifikasi dan menyiapkan pesanan Anda.")
            else:
                messages.error(request, "Pilih berkas foto bukti pembayaran terlebih dahulu.")

            return redirect('public_paid_food_order_detail', order_code=order.order_code)

    payment_setting = PaymentSetting.objects.first()

    return render(request, 'food/public_order_detail.html', {
        'order': order,
        'payment_setting': payment_setting,
    })


class PublicPaidFoodChatAPIView(APIView):
    """
    API Chat publik dua arah antara pemesan publik dan penjual/kitchen.
    """
    permission_classes = [AllowAny]

    def get(self, request, order_code):
        order = get_object_or_404(PaidFoodOrder, order_code=order_code)
        chats = order.chats.select_related('sender').order_by('sent_at')
        messages_data = []
        for c in chats:
            sender_name = c.sender_name or (c.sender.full_name or c.sender.username if c.sender else 'Pemesan')
            is_staff = bool(c.sender and (c.sender.is_superuser or getattr(c.sender, 'role', '') in ['Admin', 'Penjual', 'Kitchen', 'Petugas']))
            is_me = False
            if request.user.is_authenticated:
                is_me = (c.sender_id == request.user.id)
            else:
                is_me = (c.sender is None)

            messages_data.append({
                'id': c.id,
                'sender_name': sender_name,
                'is_me': is_me,
                'is_staff': is_staff,
                'message': c.message,
                'sent_at': timezone.localtime(c.sent_at).strftime('%d/%m %H:%M'),
            })

        return Response({
            'order_code': order.order_code,
            'status': order.status,
            'buyer_name': order.buyer_name,
            'messages': messages_data
        })

    def post(self, request, order_code):
        order = get_object_or_404(PaidFoodOrder, order_code=order_code)
        message = request.data.get('message', '').strip()
        if not message:
            return Response({'error': 'Pesan tidak boleh kosong.'}, status=status.HTTP_400_BAD_REQUEST)

        sender_user = request.user if request.user.is_authenticated else None
        sender_name = (request.user.full_name or request.user.username) if request.user.is_authenticated else order.buyer_name

        chat = PaidFoodChat.objects.create(
            order=order,
            sender=sender_user,
            sender_name=sender_name,
            message=message
        )

        is_staff = bool(sender_user and (sender_user.is_superuser or getattr(sender_user, 'role', '') in ['Admin', 'Penjual', 'Kitchen', 'Petugas']))

        return Response({
            'id': chat.id,
            'sender_name': sender_name,
            'is_me': True,
            'is_staff': is_staff,
            'message': chat.message,
            'sent_at': timezone.localtime(chat.sent_at).strftime('%d/%m %H:%M'),
        })
