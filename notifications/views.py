import json

import os

from django.shortcuts import render, redirect, get_object_or_404

from django.contrib.auth.decorators import login_required

from django.contrib import messages

from django.http import JsonResponse, HttpResponse, FileResponse

from django.db.models import Q

from django.utils import timezone

from django.core.paginator import Paginator

from django.conf import settings



from .models import InAppNotification, NotificationSetting, NotificationLog

from .services import (

    send_whatsapp_notification,

    send_whatsapp_detailed,

    clean_phone_number,

    clean_target_destination,

    check_fonnte_device_status,

    fetch_fonnte_whatsapp_groups,

    get_fonnte_token,

)





def get_user_notifications_queryset(user):

    """

    Mengambil notifikasi yang relevan dengan pengguna login:

    - Admin / Superuser: melihat seluruh notifikasi operasional

    - Role TO: HANYA bisa menerima dan melihat notifikasi yang berhubungan dengan TO

      sesuai akun TO masing-masing (recipient=user)

    - Peran Staf lainnya (Petugas, Teknisi, Kitchen, Penjual, UPU):

      melihat notifikasi khusus untuk user (recipient=user) atau broadcast peran mereka

    """

    if not user.is_authenticated:

        return InAppNotification.objects.none()



    role = str(getattr(user, 'role', '')).strip()

    is_admin = user.is_superuser or role.lower() == 'admin'



    if is_admin:

        return InAppNotification.objects.all()



    if role.lower() == 'to':

        # Role TO hanya bisa menerima dan melihat notifikasi yang berhubungan dengan TO

        # (sesuai nama akun TO masing-masing)

        return InAppNotification.objects.filter(recipient=user)



    q_filter = Q(recipient=user) | (Q(recipient__isnull=True) & (Q(target_role__icontains=role) | Q(target_role='')))

    return InAppNotification.objects.filter(q_filter)





@login_required

def unread_notifications_api(request):

    """

    Endpoint JSON untuk polling notifikasi lonceng secara real-time.

    Mengembalikan jumlah belum dibaca dan daftar 10 notifikasi terbaru.

    """

    qs = get_user_notifications_queryset(request.user)

    unread_count = qs.filter(is_read=False).count()



    latest_notifs = qs[:10]

    items = []

    now = timezone.now()



    for n in latest_notifs:

        diff = now - n.created_at

        if diff.total_seconds() < 60:

            time_ago = "Baru saja"

        elif diff.total_seconds() < 3600:

            time_ago = f"{int(diff.total_seconds() // 60)} menit lalu"

        elif diff.total_seconds() < 86400:

            time_ago = f"{int(diff.total_seconds() // 3600)} jam lalu"

        else:

            time_ago = n.created_at.strftime('%d/%m %H:%M')



        items.append({

            'id': n.id,

            'title': n.title,

            'message': n.message,

            'category': n.category,

            'link_url': n.get_target_url(),

            'is_read': n.is_read,

            'created_at': n.created_at.strftime('%d/%m/%Y %H:%M'),

            'time_ago': time_ago,

        })



    setting = NotificationSetting.get_settings()



    return JsonResponse({

        'unread_count': unread_count,

        'sound_enabled': setting.sound_enabled,

        'notifications': items,

    })





@login_required

def mark_notification_read_api(request):

    """

    Endpoint JSON untuk menandai notifikasi lonceng sebagai sudah dibaca:

    - POST { "all": true } -> tandai seluruh notifikasi user sebagai dibaca

    - POST { "id": 123 }   -> tandai satu notifikasi spesifik sebagai dibaca

    """

    if request.method != 'POST':

        return JsonResponse({'error': 'Metode tidak diizinkan.'}, status=405)



    try:

        data = json.loads(request.body.decode('utf-8')) if request.body else request.POST

    except Exception:

        data = request.POST



    mark_all = data.get('all') in [True, 'true', '1']

    notif_id = data.get('id')



    qs = get_user_notifications_queryset(request.user)



    if mark_all:

        qs.filter(is_read=False).update(is_read=True)

    elif notif_id:

        qs.filter(id=notif_id).update(is_read=True)



    remaining_unread = qs.filter(is_read=False).count()

    return JsonResponse({'success': True, 'unread_count': remaining_unread})





def check_notification_delete_permission(user):

    """

    Hanya Admin / Superuser yang berhak menghapus riwayat notifikasi.

    Untuk role selain Admin, hanya diizinkan jika secara eksplisit diberikan izin Hapus (delete)

    pada modul Riwayat Notifikasi di ActionPermission database.

    """

    if not user or not user.is_authenticated:

        return False

    if user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin':

        return True

    try:

        from access.models import ActionPermission

        return ActionPermission.objects.filter(

            role=getattr(user, 'role', ''),

            menu_key__in=['tbl_notification_history', 'notification_history'],

            action='delete',

            allowed=True

        ).exists()

    except Exception:

        return False





@login_required

def notification_history_view(request):

    """

    Halaman riwayat seluruh notifikasi sistem SADEWA.

    Mendukung filter berdasarkan kategori (Semua, Kamar, Makanan, Kerusakan), pencarian, dan pagination.

    Hak akses dikontrol oleh Super Admin melalui modul Administrasi Hak Akses.

    """

    from access.permissions import can_view, can_do

    if not can_view(request.user, 'notification_history'):

        messages.error(request, 'Akses ditolak: Role Anda tidak memiliki izin "Lihat" untuk mengakses Riwayat Notifikasi.')

        return redirect('dashboard')



    qs = get_user_notifications_queryset(request.user)



    category = request.GET.get('category', '').strip()

    if category:

        qs = qs.filter(category=category)



    search = request.GET.get('q', '').strip()

    if search:

        qs = qs.filter(Q(title__icontains=search) | Q(message__icontains=search))



    can_delete = check_notification_delete_permission(request.user)



    if request.method == 'POST':

        action = request.POST.get('action')

        if action == 'mark_all_read':

            if not can_do(request.user, 'notification_history', 'edit'):

                messages.error(request, 'Akses ditolak: Role Anda tidak memiliki izin "Ubah" pada Riwayat Notifikasi.')

                return redirect('notification_history')

            qs.filter(is_read=False).update(is_read=True)

            messages.success(request, 'Seluruh notifikasi berhasil ditandai sebagai sudah dibaca.')

            return redirect('notification_history')

        elif action in ('delete_single', 'delete_selected', 'delete_all') or request.POST.get('id') or request.POST.get('ids') or request.POST.get('all'):
            if not can_delete:
                messages.error(request, 'Akses ditolak: Hanya Admin yang memiliki izin untuk menghapus Riwayat Notifikasi.')
                return redirect('notification_history')

            delete_all = action == 'delete_all' or request.POST.get('all') in [True, 'true', '1']
            ids = []
            for k in ('ids', 'selected_ids', 'selected_notif_ids'):
                for v in request.POST.getlist(k):
                    if isinstance(v, str) and ',' in v:
                        ids.extend([int(x.strip()) for x in v.split(',') if x.strip().isdigit()])
                    elif str(v).strip().isdigit():
                        ids.append(int(str(v).strip()))
            raw_ids = request.POST.get('ids')
            if isinstance(raw_ids, str) and raw_ids.strip():
                ids.extend([int(x.strip()) for x in raw_ids.split(',') if x.strip().isdigit()])
            single_id = request.POST.get('id')
            if single_id and str(single_id).strip().isdigit():
                ids.append(int(str(single_id).strip()))
            ids = list(set(ids))

            is_admin = request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin'
            del_qs = InAppNotification.objects.all() if is_admin else qs

            if delete_all:
                if category:
                    del_qs = del_qs.filter(category=category)
                if search:
                    del_qs = del_qs.filter(Q(title__icontains=search) | Q(message__icontains=search))
                deleted_cnt, _ = del_qs.delete()
                messages.success(request, f'Seluruh riwayat notifikasi ({deleted_cnt} notifikasi) berhasil dihapus.')
            elif ids:
                deleted_cnt, _ = del_qs.filter(id__in=ids).delete()
                messages.success(request, f'{deleted_cnt} riwayat notifikasi berhasil dihapus.')
            else:
                messages.warning(request, 'Tidak ada notifikasi yang dipilih untuk dihapus.')
            return redirect('notification_history')

            if action == 'delete_single':

                notif_id = request.POST.get('id')

                deleted_cnt, _ = qs.filter(id=notif_id).delete()

                messages.success(request, 'Notifikasi berhasil dihapus.')

            elif action == 'delete_selected':

                selected_ids = request.POST.getlist('selected_ids')

                if not selected_ids:

                    raw_ids = request.POST.get('selected_ids', '')

                    selected_ids = [x.strip() for x in raw_ids.split(',') if x.strip().isdigit()]

                deleted_cnt, _ = qs.filter(id__in=selected_ids).delete()

                messages.success(request, f'{deleted_cnt} riwayat notifikasi terpilih berhasil dihapus.')

            elif action == 'delete_all':

                deleted_cnt, _ = qs.delete()

                messages.success(request, f'Seluruh riwayat notifikasi ({deleted_cnt} notifikasi) berhasil dihapus.')

            return redirect('notification_history')



    paginator = Paginator(qs, 15)

    page_number = request.GET.get('page')

    page_obj = paginator.get_page(page_number)



    unread_total = get_user_notifications_queryset(request.user).filter(is_read=False).count()



    return render(request, 'notifications/history.html', {

        'page_obj': page_obj,

        'category': category,

        'search': search,

        'unread_total': unread_total,

        'can_delete': can_delete,

    })





@login_required
@login_required
def notification_delete_view(request):
    """
    Endpoint JSON/POST untuk menghapus riwayat notifikasi (InAppNotification) khusus Admin:
    - Hapus satuan (id spesifik)
    - Hapus terpilih (bulk ids via checkbox atau list)
    - Hapus semua (all=True)
    Mendukung permintaan via form POST langsung maupun AJAX JSON.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Metode tidak diizinkan.'}, status=405)

    can_delete = check_notification_delete_permission(request.user)
    is_ajax = (
        request.headers.get('x-requested-with') == 'XMLHttpRequest'
        or request.content_type == 'application/json'
    )

    if not can_delete:
        err_msg = 'Akses ditolak: Hanya Admin yang memiliki izin untuk menghapus Riwayat Notifikasi.'
        if is_ajax:
            return JsonResponse({'success': False, 'error': err_msg}, status=403)
        messages.error(request, err_msg)
        return redirect('notification_history')

    data = {}
    if request.body and request.content_type == 'application/json':
        try:
            data = json.loads(request.body.decode('utf-8'))
        except Exception:
            data = {}
    else:
        data = request.POST

    delete_all = data.get('all') in [True, 'true', '1'] or data.get('action') == 'delete_all'

    ids = []
    if hasattr(data, 'getlist'):
        for key in ('ids', 'selected_ids', 'selected_notif_ids'):
            for item in data.getlist(key):
                if isinstance(item, str) and ',' in item:
                    ids.extend([int(x.strip()) for x in item.split(',') if x.strip().isdigit()])
                elif str(item).strip().isdigit():
                    ids.append(int(str(item).strip()))

    raw_ids = data.get('ids')
    if isinstance(raw_ids, str) and raw_ids.strip():
        ids.extend([int(x.strip()) for x in raw_ids.split(',') if x.strip().isdigit()])
    elif isinstance(raw_ids, list):
        for item in raw_ids:
            if str(item).strip().isdigit():
                ids.append(int(str(item).strip()))

    single_id = data.get('id')
    if single_id and str(single_id).strip().isdigit():
        ids.append(int(str(single_id).strip()))

    ids = list(set(ids))

    is_admin = request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin'
    qs = InAppNotification.objects.all() if is_admin else get_user_notifications_queryset(request.user)

    if delete_all:
        cat = data.get('category') or request.GET.get('category')
        if cat:
            qs = qs.filter(category=cat)
        q_search = data.get('q') or request.GET.get('q')
        if q_search:
            qs = qs.filter(Q(title__icontains=q_search) | Q(message__icontains=q_search))
        deleted_count, _ = qs.delete()
        msg = f'Seluruh riwayat notifikasi ({deleted_count} notifikasi) berhasil dihapus.'
    elif ids:
        deleted_count, _ = qs.filter(id__in=ids).delete()
        msg = f'{deleted_count} riwayat notifikasi berhasil dihapus.'
    else:
        if is_ajax:
            return JsonResponse({'success': False, 'error': 'Tidak ada notifikasi yang dipilih untuk dihapus.'}, status=400)
        messages.warning(request, 'Tidak ada notifikasi yang dipilih untuk dihapus.')
        return redirect('notification_history')

    if is_ajax:
        return JsonResponse({'success': True, 'deleted_count': deleted_count, 'message': msg})

    messages.success(request, msg)
    return redirect('notification_history')



    data = {}

    if request.body and request.content_type == 'application/json':

        try:

            data = json.loads(request.body.decode('utf-8'))

        except Exception:

            data = {}

    else:

        data = request.POST



    ids = data.get('ids')

    if isinstance(ids, str):

        ids = [int(x.strip()) for x in ids.split(',') if x.strip().isdigit()]

    elif isinstance(ids, list):

        ids = [int(x) for x in ids if str(x).isdigit()]

    else:

        single_id = data.get('id')

        if single_id and str(single_id).isdigit():

            ids = [int(single_id)]

        else:

            ids = []



    delete_all = data.get('all') in [True, 'true', '1']

    qs = get_user_notifications_queryset(request.user)



    if delete_all:

        cat = data.get('category') or request.GET.get('category')

        if cat:

            qs = qs.filter(category=cat)

        q_search = data.get('q') or request.GET.get('q')

        if q_search:

            qs = qs.filter(Q(title__icontains=q_search) | Q(message__icontains=q_search))

        deleted_count, _ = qs.delete()

        msg = f'Seluruh riwayat notifikasi ({deleted_count} notifikasi) berhasil dihapus.'

    elif ids:

        deleted_count, _ = qs.filter(id__in=ids).delete()

        msg = f'{deleted_count} riwayat notifikasi berhasil dihapus.'

    else:

        if is_ajax:

            return JsonResponse({'success': False, 'error': 'Tidak ada notifikasi yang dipilih untuk dihapus.'}, status=400)

        messages.warning(request, 'Tidak ada notifikasi yang dipilih untuk dihapus.')

        return redirect('notification_history')



    if is_ajax:

        return JsonResponse({'success': True, 'deleted_count': deleted_count, 'message': msg})



    messages.success(request, msg)

    return redirect('notification_history')





@login_required

def notification_open_redirect_view(request, pk):

    """

    Menandai notifikasi spesifik sebagai sudah dibaca, kemudian langsung mengarahkan (redirect)

    ke halaman operasional terkait tanpa risiko kegagalan tautan 404.

    """

    from access.permissions import can_view

    if not can_view(request.user, 'notification_history'):

        messages.error(request, 'Akses ditolak: Role Anda tidak memiliki izin untuk membuka notifikasi.')

        return redirect('dashboard')



    notif = get_object_or_404(InAppNotification, pk=pk)

    notif.is_read = True

    notif.save(update_fields=['is_read'])

    return redirect(notif.get_target_url())





@login_required

def notification_settings_view(request):

    """

    Pusat Pengaturan Notifikasi Lonceng & WhatsApp (Khusus Admin / Petugas Berwenang).

    - Status koneksi perangkat WhatsApp di gateway Fonnte

    - Konfigurasi Token API Fonnte

    - Konfigurasi target nomor WA per kategori (Kamar, Makanan, Kerusakan)

    - Toggle saklar kirim WA

    - Toggle suara lonceng

    - Fitur uji coba kirim pesan WhatsApp (Test WA) dengan pelaporan error presisi

    """

    from access.permissions import can_view, can_do

    if not can_view(request.user, 'notification_settings'):

        messages.error(request, 'Akses ditolak: Anda tidak memiliki hak akses untuk membuka Pengaturan Notifikasi.')

        return redirect('dashboard')



    setting = NotificationSetting.get_settings()



    if request.method == 'POST':

        action = request.POST.get('action')



        if action == 'save_settings':

            if not can_do(request.user, 'notification_settings', 'edit'):

                messages.error(request, 'Akses ditolak: Anda tidak memiliki hak akses untuk mengubah pengaturan notifikasi.')

                return redirect('notification_settings')



            setting.fonnte_token = request.POST.get('fonnte_token', '').strip()

            setting.wa_target_booking = request.POST.get('wa_target_booking', '').strip()

            setting.wa_target_food = request.POST.get('wa_target_food', '').strip()

            setting.wa_target_damage = request.POST.get('wa_target_damage', '').strip()



            setting.wa_group_booking = request.POST.get('wa_group_booking', '').strip()

            setting.wa_group_food = request.POST.get('wa_group_food', '').strip()

            setting.wa_group_damage = request.POST.get('wa_group_damage', '').strip()



            setting.send_wa_booking = request.POST.get('send_wa_booking') in ['1', 'on', 'true']

            setting.send_wa_food = request.POST.get('send_wa_food') in ['1', 'on', 'true']

            setting.send_wa_damage = request.POST.get('send_wa_damage') in ['1', 'on', 'true']



            setting.send_wa_group_booking = request.POST.get('send_wa_group_booking') in ['1', 'on', 'true']

            setting.send_wa_group_food = request.POST.get('send_wa_group_food') in ['1', 'on', 'true']

            setting.send_wa_group_damage = request.POST.get('send_wa_group_damage') in ['1', 'on', 'true']



            setting.sound_enabled = request.POST.get('sound_enabled') in ['1', 'on', 'true']



            setting.save()

            messages.success(request, 'Pengaturan notifikasi lonceng, nomor staf, target WA Grup, dan Token Fonnte berhasil disimpan!')

            return redirect('notification_settings')



        elif action == 'test_wa':

            test_number = clean_target_destination(request.POST.get('test_number', ''))

            test_category = request.POST.get('test_category', 'booking')



            if not test_number:

                messages.error(request, 'Silakan masukkan nomor WhatsApp atau Group ID tujuan pengujian.')

                return redirect('notification_settings')



            cat_labels = {

                'booking': 'Pemesanan Kamar',

                'food': 'Pesanan Makanan',

                'damage': 'Laporan Kerusakan'

            }

            label = cat_labels.get(test_category, 'Notifikasi')

            time_now = timezone.localtime().strftime('%d/%m/%Y %H:%M:%S')



            test_message = (

                f"🔔 *UJI COBA NOTIFIKASI SADEWA ({label.upper()})*\n\n"

                f"Pesan ini adalah pesan uji coba integrasi WhatsApp sistem SADEWA BP3 Curug.\n"

                f"• Target Tujuan: {test_number}\n"

                f"• Waktu Uji Coba: {time_now} WIB\n"

                f"• Operator Penguji: {request.user.full_name or request.user.username}\n\n"

                f"Sistem notifikasi WhatsApp berfungsi dengan baik."

            )



            is_sent, status_desc = send_whatsapp_detailed(test_number, test_message, booking_code='TEST-WA')

            if is_sent:

                messages.success(request, f"Pesan uji coba WhatsApp berhasil dikirim ke {test_number}!")

            else:

                messages.error(request, f"Gagal mengirim WhatsApp ke {test_number}: {status_desc}")

            return redirect('notification_settings')



    # Periksa status perangkat Fonnte secara langsung

    active_token = get_fonnte_token()

    device_info = check_fonnte_device_status(active_token)



    recent_logs = NotificationLog.objects.all().order_by('-created_at')[:10]



    return render(request, 'notifications/settings.html', {

        'setting': setting,

        'active_token': active_token,

        'device_info': device_info,

        'recent_logs': recent_logs,

    })





@login_required

def fetch_fonnte_groups_api(request):

    """

    Endpoint JSON AJAX untuk mengambil daftar grup WhatsApp aktif dari gateway Fonnte.

    Memerlukan hak akses view pada modul notification_settings.

    """

    from access.permissions import can_view

    if not can_view(request.user, 'notification_settings'):

        return JsonResponse({'status': False, 'groups': [], 'message': 'Akses ditolak.'}, status=403)



    token = request.GET.get('token') or None

    result = fetch_fonnte_whatsapp_groups(token)

    return JsonResponse(result)





def service_worker_view(request):

    """

    Menyajikan berkas Service Worker pada root URL (/sw.js)

    dengan header Service-Worker-Allowed: / agar memiliki scope menyeluruh.

    """

    sw_path = os.path.join(settings.BASE_DIR, 'static', 'sw.js')

    if os.path.exists(sw_path):

        response = FileResponse(open(sw_path, 'rb'), content_type='application/javascript')

        response['Service-Worker-Allowed'] = '/'

        response['Cache-Control'] = 'no-cache'

        return response

    return HttpResponse("// SADEWA Service Worker", content_type='application/javascript')





def manifest_view(request):

    """

    Menyajikan Web App Manifest PWA SADEWA (/manifest.json).

    """

    manifest_path = os.path.join(settings.BASE_DIR, 'static', 'manifest.json')

    if os.path.exists(manifest_path):

        response = FileResponse(open(manifest_path, 'rb'), content_type='application/json')

        response['Cache-Control'] = 'no-cache'

        return response

    return HttpResponse("{}", content_type='application/json')

